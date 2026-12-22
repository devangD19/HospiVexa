"""Honest stdlib SMTP email helper with safe dev/demo-only local email preview mailbox.

- When SMTP is configured: sends real email via SMTP (`sent=True, mode="smtp"`).
- When SMTP is NOT configured in development/demo/testing (and LOCAL_EMAIL_PREVIEW=true):
  captures the message to a private local directory (`backend/private_storage/local_mailbox/`)
  and returns `sent=False, captured_locally=True, mode="local_email_preview"`.
  NEVER claims the email was delivered, NEVER logs tokens, and is COMPLETELY DISABLED in production.
- Otherwise (production without SMTP or preview disabled): returns `sent=False, captured_locally=False`.
"""

from datetime import datetime, timezone
from email.message import EmailMessage
import html
import json
import logging
from pathlib import Path
import re
import smtplib
import uuid
from flask import current_app, has_app_context
from config.settings import Config

logger = logging.getLogger(__name__)
_MAX_PREVIEW_FILES = 100
_SAFE_PREVIEW_ID = re.compile(r"^[a-f0-9]{32}$")
_URL_REGEX = re.compile(r"https?://[^\s]+")


def _app_cfg():
    return current_app.config if has_app_context() else {}


def _cfg(name, default=""):
    if has_app_context() and name in current_app.config:
        return current_app.config[name]
    return getattr(Config, name, default)


def _mailbox_dir():
    raw = _cfg("LOCAL_MAILBOX_DIR", Config.LOCAL_MAILBOX_DIR)
    return Path(raw).resolve()


def is_email_configured():
    return Config.is_email_configured(_app_cfg())


def is_local_email_preview_enabled():
    return Config.is_local_email_preview_enabled(_app_cfg())


def _prune_old_previews(mailbox_dir):
    files = sorted(mailbox_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old_file in files[_MAX_PREVIEW_FILES:]:
        try:
            old_file.unlink()
        except OSError:
            pass


def _capture_local_preview(to_email, subject, body_text, category="general", metadata=None):
    """Persist a captured email locally for dev/demo inspection without logging secrets/tokens."""
    if not is_local_email_preview_enabled():
        return None

    mailbox_dir = _mailbox_dir()
    mailbox_dir.mkdir(parents=True, exist_ok=True)
    preview_id = uuid.uuid4().hex
    now_iso = datetime.now(timezone.utc).isoformat()
    urls = _URL_REGEX.findall(body_text or "")

    record = {
        "id": preview_id,
        "mode": "local_email_preview",
        "category": str(category or "general")[:40],
        "to_email": str(to_email or "").strip()[:190],
        "subject": str(subject or "")[:200],
        "body_text": str(body_text or ""),
        "action_url": urls[0] if urls else None,
        "created_at": now_iso,
        "delivered": False,
        "notice": "LOCAL EMAIL PREVIEW — Not delivered over SMTP.",
    }
    if isinstance(metadata, dict):
        if metadata.get("demo_otp"):
            record["demo_otp"] = str(metadata["demo_otp"])
            record["notice"] = "LOCAL DEMO OTP — Not delivered over SMTP. Disabled in production."
        if metadata.get("expires_at"):
            record["expires_at"] = str(metadata["expires_at"])
    target = (mailbox_dir / f"{preview_id}.json").resolve()
    target.write_text(json.dumps(record, indent=2), encoding="utf-8")
    _prune_old_previews(mailbox_dir)

    domain = record["to_email"].rsplit("@", 1)[-1] if "@" in record["to_email"] else "unknown"
    logger.info(
        "Captured LOCAL EMAIL PREVIEW (id=%s, category=%s, recipient_domain=%s). No real email sent.",
        preview_id,
        record["category"],
        domain,
    )
    return record


def list_local_email_previews(limit=50):
    """Return captured local email previews newest-first (empty outside dev/demo)."""
    if not is_local_email_preview_enabled():
        return []
    mailbox_dir = _mailbox_dir()
    if not mailbox_dir.is_dir():
        return []
    items = []
    files = sorted(mailbox_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in files[: max(1, min(int(limit), _MAX_PREVIEW_FILES))]:
        try:
            items.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return items


def delete_local_email_preview(preview_id):
    """Delete one captured local email preview safely by strict hex ID."""
    if not is_local_email_preview_enabled():
        return False
    if not _SAFE_PREVIEW_ID.match(str(preview_id or "")):
        return False
    target = (_mailbox_dir() / f"{preview_id}.json").resolve()
    if not str(target).startswith(str(_mailbox_dir())) or not target.is_file():
        return False
    target.unlink()
    return True


def clear_local_email_previews():
    """Remove all captured local email preview files (dev/demo only)."""
    if not is_local_email_preview_enabled():
        return 0
    mailbox_dir = _mailbox_dir()
    if not mailbox_dir.is_dir():
        return 0
    removed = 0
    for path in mailbox_dir.glob("*.json"):
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def send_email(to_email, subject, body_text, category="general", metadata=None):
    """Send via SMTP when configured, or capture locally in dev/demo preview mode.

    Never claims `sent=True` when only captured locally.
    """
    if not is_email_configured():
        if is_local_email_preview_enabled():
            record = _capture_local_preview(
                to_email,
                subject,
                body_text,
                category=category,
                metadata=metadata,
            )
            if record:
                return {
                    "sent": False,
                    "captured_locally": True,
                    "mode": "local_email_preview",
                    "preview_id": record["id"],
                    "reason": "smtp_not_configured_local_preview",
                }
        return {
            "sent": False,
            "captured_locally": False,
            "mode": "unavailable",
            "reason": "smtp_not_configured",
        }

    host = str(_cfg("SMTP_HOST")).strip()
    port = int(_cfg("SMTP_PORT", 587))
    user = str(_cfg("SMTP_USERNAME", "") or _cfg("SMTP_USER", "")).strip()
    password = str(_cfg("SMTP_PASSWORD", ""))
    sender = str(_cfg("SMTP_FROM_EMAIL")).strip()
    use_tls = bool(_cfg("SMTP_USE_TLS", True))

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body_text)

    app_base = str(_cfg("APP_BASE_URL", Config.APP_BASE_URL) or "").rstrip("/")
    logo_html = (
        f'<img src="{html.escape(app_base)}/assets/hospivexa-logo-light.png" alt="HospiVexa" style="height:32px;display:block;" />'
        if app_base.startswith(("https://", "http://"))
        else '<strong style="color:#F7F6F2;font-size:18px;">HospiVexa</strong>'
    )
    escaped_body = html.escape(body_text or "").replace("\n", "<br />")
    html_body = (
        '<!doctype html><html><body style="margin:0;padding:24px;background:#F7F6F2;font-family:Arial,sans-serif;color:#292D2A;">'
        '<div style="max-width:560px;margin:0 auto;background:#FFFFFF;border:1px solid #DDD8CE;border-radius:8px;overflow:hidden;">'
        f'<div style="background:#1F4A37;padding:18px 24px;">{logo_html}'
        '<div style="color:#D7E0DA;font-size:11px;margin-top:4px;">Connecting Hospitals, Caring for Patients.</div></div>'
        f'<div style="padding:24px;font-size:14px;line-height:1.6;">{escaped_body}</div>'
        '<div style="padding:12px 24px;background:#F0EEE8;color:#5F645F;font-size:11px;">'
        'Sent by HospiVexa · Hospital Communication Platform</div></div></body></html>'
    )
    msg.add_alternative(html_body, subtype="html")

    try:
        with smtplib.SMTP(host, port, timeout=15) as server:
            if use_tls:
                server.starttls()
            if user and password:
                server.login(user, password)
            server.send_message(msg)
        return {"sent": True, "captured_locally": False, "mode": "smtp"}
    except Exception as exc:
        logger.exception("SMTP email delivery failed")
        return {
            "sent": False,
            "captured_locally": False,
            "mode": "smtp",
            "reason": "smtp_delivery_failed",
            "error": str(exc),
        }
