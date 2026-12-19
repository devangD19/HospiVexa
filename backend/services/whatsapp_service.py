import hashlib
import hmac
import requests

from config.settings import Config
from database.db import db_cursor
from services.errors import APIError
from services.template_service import extract_variable_count


def format_whatsapp_recipient(phone_number):
    """Strip leading '+' for Meta Cloud API recipient format."""
    return (phone_number or "").strip().lstrip("+")


def build_template_payload(to_phone, template_name, language_code, body_parameters=None):
    """Build an official Meta WhatsApp Business Cloud API template message payload."""
    components = []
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


def send_template_message(to_phone, template_name, language_code, body_parameters=None):
    """Send a template message via Meta WhatsApp Cloud API and return structured result."""
    payload = build_template_payload(
        to_phone=to_phone,
        template_name=template_name,
        language_code=language_code,
        body_parameters=body_parameters,
    )

    if not Config.is_whatsapp_configured():
        return {
            "success": False,
            "configured": False,
            "message_id": None,
            "error_code": "WHATSAPP_NOT_CONFIGURED",
            "error_message": (
                "Meta WhatsApp Cloud API credentials (WHATSAPP_PHONE_NUMBER_ID, "
                "WHATSAPP_ACCESS_TOKEN) are not configured in backend/.env."
            ),
            "payload": payload,
        }

    url = (
        f"https://graph.facebook.com/{Config.WHATSAPP_API_VERSION}/"
        f"{Config.WHATSAPP_PHONE_NUMBER_ID}/messages"
    )
    headers = {
        "Authorization": f"Bearer {Config.WHATSAPP_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }

    try:
        response = requests.post(url, json=payload, headers=headers, timeout=15)
        resp_data = response.json() if response.content else {}
    except requests.RequestException as exc:
        return {
            "success": False,
            "configured": True,
            "message_id": None,
            "error_code": "NETWORK_ERROR",
            "error_message": f"Failed to reach Meta WhatsApp Cloud API: {exc}",
            "payload": payload,
        }

    if response.status_code in (200, 201) and resp_data.get("messages"):
        return {
            "success": True,
            "configured": True,
            "message_id": resp_data["messages"][0].get("id"),
            "error_code": None,
            "error_message": None,
            "payload": payload,
            "response": resp_data,
        }

    error_info = resp_data.get("error", {})
    return {
        "success": False,
        "configured": True,
        "message_id": None,
        "error_code": str(error_info.get("code") or response.status_code),
        "error_message": error_info.get("message") or f"Meta API returned HTTP {response.status_code}",
        "payload": payload,
        "response": resp_data,
    }


def sync_templates_from_meta(admin_id):
    """Fetch approved/pending templates from Meta WABA API and upsert locally."""
    if not Config.WHATSAPP_BUSINESS_ACCOUNT_ID or not Config.WHATSAPP_ACCESS_TOKEN:
        raise APIError(
            "WHATSAPP_BUSINESS_ACCOUNT_ID and WHATSAPP_ACCESS_TOKEN must be configured in backend/.env to sync templates from Meta.",
            400,
        )

    url = (
        f"https://graph.facebook.com/{Config.WHATSAPP_API_VERSION}/"
        f"{Config.WHATSAPP_BUSINESS_ACCOUNT_ID}/message_templates"
    )
    headers = {"Authorization": f"Bearer {Config.WHATSAPP_ACCESS_TOKEN}"}

    try:
        response = requests.get(url, headers=headers, params={"limit": 100}, timeout=15)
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
                variable_count = extract_variable_count(body_text, header_text)
            except APIError:
                variable_count = 0

            cur.execute(
                """
                INSERT INTO whatsapp_templates
                    (name, category, language_code, header_text, body_text, footer_text,
                     variable_count, meta_template_id, approval_status, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    category = VALUES(category),
                    header_text = VALUES(header_text),
                    body_text = VALUES(body_text),
                    footer_text = VALUES(footer_text),
                    variable_count = VALUES(variable_count),
                    meta_template_id = VALUES(meta_template_id),
                    approval_status = VALUES(approval_status)
                """,
                (
                    name,
                    category if category in {"UTILITY", "MARKETING", "AUTHENTICATION"} else "UTILITY",
                    language,
                    header_text,
                    body_text,
                    footer_text,
                    variable_count,
                    meta_id,
                    status if status in {"APPROVED", "PENDING", "REJECTED", "DRAFT"} else "PENDING",
                    admin_id,
                ),
            )
            synced_count += 1

    return {"synced_count": synced_count}


def verify_webhook_signature(raw_body, signature_header):
    """Verify Meta X-Hub-Signature-256 header when WHATSAPP_APP_SECRET is set."""
    if not Config.WHATSAPP_APP_SECRET:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False

    expected_sig = "sha256=" + hmac.new(
        Config.WHATSAPP_APP_SECRET.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected_sig, signature_header)
