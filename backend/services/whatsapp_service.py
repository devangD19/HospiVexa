import hashlib
import hmac
import logging
import time
from flask import current_app, has_app_context
import requests

from config.settings import Config
from database.db import db_cursor
from services.errors import APIError
from services.template_service import extract_template_variable_counts

logger = logging.getLogger(__name__)
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def _cfg(name, default=None):
    if has_app_context() and name in current_app.config:
        return current_app.config[name]
    return getattr(Config, name, default)


def format_whatsapp_recipient(phone_number):
    """Strip leading '+' for Meta Cloud API recipient format."""
    return (phone_number or "").strip().lstrip("+")


def build_template_payload(
    to_phone,
    template_name,
    language_code,
    body_parameters=None,
    header_parameters=None,
):
    """Build an official Meta WhatsApp Business Cloud API template message payload.

    Supports both header text parameters and body text parameters per Meta Cloud API spec.
    """
    components = []
    if header_parameters:
        components.append({
            "type": "header",
            "parameters": [
                {"type": "text", "text": str(value)}
                for value in header_parameters
            ],
        })
    if body_parameters:
        components.append({
            "type": "body",
            "parameters": [
                {"type": "text", "text": str(value)}
                for value in body_parameters
            ],
        })

    template_obj = {
        "name": template_name,
        "language": {"code": language_code or "en"},
    }
    if components:
        template_obj["components"] = components

    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": format_whatsapp_recipient(to_phone),
        "type": "template",
        "template": template_obj,
    }


def send_template_message(
    to_phone,
    template_name,
    language_code,
    body_parameters=None,
    header_parameters=None,
    max_retries=None,
    backoff_seconds=None,
):
    """Send a template message via Meta WhatsApp Cloud API with safe retries on transient errors."""
    payload = build_template_payload(
        to_phone=to_phone,
        template_name=template_name,
        language_code=language_code,
        body_parameters=body_parameters,
        header_parameters=header_parameters,
    )

    phone_number_id = _cfg("WHATSAPP_PHONE_NUMBER_ID", "")
    access_token = _cfg("WHATSAPP_ACCESS_TOKEN", "")
    api_version = _cfg("WHATSAPP_API_VERSION", "v21.0")
    timeout = int(_cfg("WHATSAPP_API_TIMEOUT_SECONDS", 15))
    retries = int(
        _cfg("CAMPAIGN_DISPATCH_MAX_RETRIES", 2) if max_retries is None else max_retries
    )
    backoff = float(
        _cfg("CAMPAIGN_DISPATCH_BACKOFF_SECONDS", 0.5)
        if backoff_seconds is None
        else backoff_seconds
    )

    if not phone_number_id or not access_token:
        return {
            "success": False,
            "configured": False,
            "attempts": 0,
            "message_id": None,
            "error_code": "WHATSAPP_NOT_CONFIGURED",
            "error_message": (
                "Meta WhatsApp Cloud API credentials (WHATSAPP_PHONE_NUMBER_ID, "
                "WHATSAPP_ACCESS_TOKEN) are not configured in backend/.env."
            ),
            "payload": payload,
        }

    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }

    last_error = None
    attempts = 0
    for attempt in range(retries + 1):
        attempts = attempt + 1
        try:
            response = requests.post(url, json=payload, headers=headers, timeout=timeout)
            resp_data = response.json() if response.content else {}
        except requests.RequestException as exc:
            last_error = ("NETWORK_ERROR", f"Failed to reach Meta WhatsApp Cloud API: {exc}", {})
            if attempt < retries:
                time.sleep(backoff * (2 ** attempt))
                continue
            return {
                "success": False,
                "configured": True,
                "attempts": attempts,
                "message_id": None,
                "error_code": last_error[0],
                "error_message": last_error[1],
                "payload": payload,
            }

        if response.status_code in (200, 201) and resp_data.get("messages"):
            return {
                "success": True,
                "configured": True,
                "attempts": attempts,
                "message_id": resp_data["messages"][0].get("id"),
                "error_code": None,
                "error_message": None,
                "payload": payload,
                "response": resp_data,
            }

        error_info = resp_data.get("error", {})
        err_code = str(error_info.get("code") or response.status_code)
        err_msg = error_info.get("message") or f"Meta API returned HTTP {response.status_code}"
        last_error = (err_code, err_msg, resp_data)

        if response.status_code in _RETRYABLE_STATUS_CODES and attempt < retries:
            time.sleep(backoff * (2 ** attempt))
            continue
        break

    return {
        "success": False,
        "configured": True,
        "attempts": attempts,
        "message_id": None,
        "error_code": last_error[0],
        "error_message": last_error[1],
        "payload": payload,
        "response": last_error[2],
    }


def sync_templates_from_meta(hospital_id, admin_id):
    """Fetch approved/pending templates from Meta WABA API and upsert locally."""
    waba_id = _cfg("WHATSAPP_BUSINESS_ACCOUNT_ID", "")
    access_token = _cfg("WHATSAPP_ACCESS_TOKEN", "")
    api_version = _cfg("WHATSAPP_API_VERSION", "v21.0")
    timeout = int(_cfg("WHATSAPP_API_TIMEOUT_SECONDS", 15))

    if not waba_id or not access_token:
        raise APIError(
            "WHATSAPP_BUSINESS_ACCOUNT_ID and WHATSAPP_ACCESS_TOKEN must be configured in backend/.env to sync templates from Meta.",
            400,
        )

    url = f"https://graph.facebook.com/{api_version}/{waba_id}/message_templates"
    headers = {"Authorization": f"Bearer {access_token}"}

    try:
        response = requests.get(url, headers=headers, params={"limit": 100}, timeout=timeout)
        data = response.json() if response.content else {}
    except requests.RequestException as exc:
        raise APIError(f"Failed to contact Meta Graph API: {exc}", 502) from exc

    if response.status_code != 200:
        err_msg = data.get("error", {}).get("message") or f"Meta API returned HTTP {response.status_code}"
        raise APIError(f"Meta template sync failed: {err_msg}", 502)

    synced_count = 0
    with db_cursor(commit=True) as cur:
        for item in data.get("data", []):
            name = item.get("name", "").strip().lower()
            language = item.get("language", "en").strip()
            category = item.get("category", "UTILITY").upper()
            status = item.get("status", "PENDING").upper()
            meta_id = str(item.get("id") or "") or None

            header_text = None
            body_text = ""
            footer_text = None
            for comp in item.get("components", []):
                comp_type = comp.get("type", "").upper()
                if comp_type == "HEADER" and comp.get("format") == "TEXT":
                    header_text = comp.get("text")
                elif comp_type == "BODY":
                    body_text = comp.get("text") or ""
                elif comp_type == "FOOTER":
                    footer_text = comp.get("text")

            if not name or not body_text:
                continue

            try:
                header_var_count, body_var_count, variable_count = extract_template_variable_counts(
                    body_text, header_text
                )
            except APIError:
                header_var_count, body_var_count, variable_count = 0, 0, 0

            cur.execute(
                """
                INSERT INTO whatsapp_templates
                    (hospital_id, name, category, language_code, header_text, body_text, footer_text,
                     variable_count, header_variable_count, body_variable_count,
                     meta_template_id, approval_status, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    category = VALUES(category),
                    header_text = VALUES(header_text),
                    body_text = VALUES(body_text),
                    footer_text = VALUES(footer_text),
                    variable_count = VALUES(variable_count),
                    header_variable_count = VALUES(header_variable_count),
                    body_variable_count = VALUES(body_variable_count),
                    meta_template_id = VALUES(meta_template_id),
                    approval_status = VALUES(approval_status)
                """,
                (
                    hospital_id,
                    name,
                    category if category in {"UTILITY", "MARKETING", "AUTHENTICATION"} else "UTILITY",
                    language,
                    header_text,
                    body_text,
                    footer_text,
                    variable_count,
                    header_var_count,
                    body_var_count,
                    meta_id,
                    status if status in {"APPROVED", "PENDING", "REJECTED", "DRAFT"} else "PENDING",
                    admin_id,
                ),
            )
            synced_count += 1

    return {"synced_count": synced_count}


def verify_webhook_signature(raw_body, signature_header):
    """Verify Meta X-Hub-Signature-256 header strictly (fail-closed by default).

    When WHATSAPP_APP_SECRET is unset, requests are REJECTED unless
    ALLOW_UNSIGNED_WEBHOOKS=true AND the app is NOT running in production.
    """
    app_secret = str(_cfg("WHATSAPP_APP_SECRET", "") or "").strip()
    allow_unsigned = bool(_cfg("ALLOW_UNSIGNED_WEBHOOKS", False))
    app_cfg = current_app.config if has_app_context() else {}
    is_prod = Config.is_production(app_cfg)

    if not app_secret:
        if allow_unsigned and not is_prod:
            logger.warning("Accepting unsigned webhook because ALLOW_UNSIGNED_WEBHOOKS=true in non-production.")
            return True
        return False

    if not signature_header or not signature_header.startswith("sha256="):
        return False

    expected_sig = "sha256=" + hmac.new(
        app_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected_sig, signature_header)
