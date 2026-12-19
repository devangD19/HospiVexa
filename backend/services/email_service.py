"""Honest stdlib SMTP email helper (no fake sends when SMTP is unconfigured)."""

from email.message import EmailMessage
import logging
import smtplib
from flask import current_app, has_app_context
from config.settings import Config

logger = logging.getLogger(__name__)


def _cfg(name, default=""):
    if has_app_context() and name in current_app.config:
        return current_app.config[name]
    return getattr(Config, name, default)


def is_email_configured():
    return bool(str(_cfg("SMTP_HOST", "")).strip() and str(_cfg("SMTP_FROM_EMAIL", "")).strip())


def send_email(to_email, subject, body_text):
    """Send a plain-text email via SMTP when configured.

    Returns {"sent": True} on success, or {"sent": False, "reason": ...} honestly.
    """
    if not is_email_configured():
        return {
            "sent": False,
            "reason": "smtp_not_configured",
        }

    host = str(_cfg("SMTP_HOST")).strip()
    port = int(_cfg("SMTP_PORT", 587))
    user = str(_cfg("SMTP_USER", "")).strip()
    password = str(_cfg("SMTP_PASSWORD", ""))
    sender = str(_cfg("SMTP_FROM_EMAIL")).strip()
    use_tls = bool(_cfg("SMTP_USE_TLS", True))

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body_text)

    try:
        with smtplib.SMTP(host, port, timeout=15) as server:
            if use_tls:
                server.starttls()
            if user and password:
                server.login(user, password)
            server.send_message(msg)
        return {"sent": True}
    except Exception as exc:
        logger.exception("SMTP email delivery failed for recipient domain")
        return {
            "sent": False,
            "reason": "smtp_delivery_failed",
            "error": str(exc),
        }
