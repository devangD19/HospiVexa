import hashlib
import hmac
import json
import logging
import re
import time
import uuid
from flask import current_app, has_app_context
from mysql.connector import IntegrityError
import requests

from config.settings import Config
from database.db import db_cursor
from services.crypto_service import decrypt_secret, encrypt_secret, is_credential_set
from services.errors import APIError
from services.template_service import extract_template_variable_counts
from services.validation import normalize_phone_number

logger = logging.getLogger(__name__)
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
_API_VERSION_REGEX = re.compile(r"^v\d+\.\d+$")
_CONNECTION_STATUSES = {
    "not_configured",
    "verification_required",
    "connected",
    "connection_failed",
    "token_invalid",
}


def _cfg(name, default=None):
    if has_app_context() and name in current_app.config:
        return current_app.config[name]
    return getattr(Config, name, default)


def _derive_connection_status(row):
    """Return normalized Phase 6 connection status for a hospital config row."""
    if not row:
        return "not_configured"
    has_phone = bool(row.get("phone_number_id"))
    has_token = is_credential_set(row.get("access_token_encrypted"))
    if not has_phone or not has_token or not row.get("is_active"):
        return "not_configured"
    raw = (row.get("connection_status") or "").strip().lower()
    if raw in _CONNECTION_STATUSES and raw != "not_configured":
        return raw
    val_status = (row.get("last_validation_status") or "").strip().lower()
    if val_status == "valid":
        return "connected"
    if val_status == "token_invalid":
        return "token_invalid"
    if val_status in {"invalid", "network_error", "connection_failed"}:
        return "connection_failed"
    return "verification_required"


def _classify_meta_error(status_code, data):
    """Translate Meta Graph API error responses into safe, user-friendly messages and status."""
    err_obj = (data or {}).get("error") or {}
    code = err_obj.get("code")
    subcode = err_obj.get("error_subcode")
    raw_msg = str(err_obj.get("message") or "").strip()

    if status_code == 401 or code == 190:
        if subcode in {463, 467}:
            return (
                "token_invalid",
                "Access token has expired or been invalidated. Generate a new System User token in Meta Business Manager.",
            )
        return (
            "token_invalid",
            "Access token is invalid or revoked. Verify the token in Meta Business Manager.",
        )

    if status_code == 429 or code in {4, 17, 32, 613, 80007}:
        return (
            "connection_failed",
            "Meta API rate limit reached. Wait a few minutes and retry verification.",
        )

    if status_code == 403 or code in {10, 200, 294}:
        return (
            "connection_failed",
            "Missing Meta API permissions. Ensure the token grants whatsapp_business_management and whatsapp_business_messaging.",
        )

    if code == 100:
        lower = raw_msg.lower()
        if "unsupported get request" in lower or "does not exist" in lower:
            return (
                "connection_failed",
                "Invalid Phone Number ID or WhatsApp Business Account ID, or the token cannot access that resource.",
            )
        return (
            "connection_failed",
            "Meta rejected the request parameters. Double-check your Phone Number ID, WABA ID, and Graph API version.",
        )

    safe_detail = raw_msg[:180] if raw_msg else f"HTTP {status_code}"
    return ("connection_failed", f"Meta verification failed ({safe_detail}).")


def _mask_phone(phone):
    """Mask phone number for safe audit logging (keep last 4 digits only)."""
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) <= 4:
        return "****"
    return f"***{digits[-4:]}"


def get_hospital_whatsapp_status(hospital_id):
    """Return non-secret WhatsApp config metadata strictly for hospital_id (NEVER returns tokens)."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT api_version, waba_id, phone_number_id,
                   display_phone_number, verified_name,
                   access_token_encrypted, app_secret_encrypted, webhook_verify_token_encrypted,
                   is_active, connection_status,
                   last_validated_at, last_success_at, last_webhook_at,
                   last_validation_status, last_validation_message,
                   updated_at
            FROM hospital_whatsapp_configs
            WHERE hospital_id = %s
            LIMIT 1
            """,
            (hospital_id,),
        )
        row = cur.fetchone()

    if not row:
        return {
            "source": "unconfigured",
            "api_version": _cfg("WHATSAPP_API_VERSION", "v21.0"),
            "waba_id": "",
            "phone_number_id": "",
            "display_phone_number": None,
            "verified_name": None,
            "has_phone_number_id": False,
            "has_business_account_id": False,
            "has_access_token": False,
            "has_app_secret": False,
            "has_webhook_verify_token": False,
            "configured": False,
            "connection_status": "not_configured",
            "webhook_configured": False,
            "simulated_mode": _is_simulated_mode(),
            "is_active": False,
            "webhook_fail_closed": True,
            "last_validated_at": None,
            "last_success_at": None,
            "last_webhook_at": None,
            "last_validation_status": None,
            "last_validation_message": None,
            "webhook_url_path": f"/api/webhooks/whatsapp/{hospital_id}",
        }

    has_phone = bool(row["phone_number_id"])
    has_token = is_credential_set(row["access_token_encrypted"])
    has_secret = is_credential_set(row["app_secret_encrypted"])
    has_verify = is_credential_set(row["webhook_verify_token_encrypted"])
    conn_status = _derive_connection_status(row)

    return {
        "source": "hospital",
        "api_version": row["api_version"] or "v21.0",
        "waba_id": row["waba_id"] or "",
        "phone_number_id": row["phone_number_id"] or "",
        "display_phone_number": row["display_phone_number"],
        "verified_name": row["verified_name"],
        "has_phone_number_id": has_phone,
        "has_business_account_id": bool(row["waba_id"]),
        "has_access_token": has_token,
        "has_app_secret": has_secret,
        "has_webhook_verify_token": has_verify,
        "configured": bool(has_phone and has_token and row["is_active"]),
        "connection_status": conn_status,
        "webhook_configured": bool(has_secret and has_verify),
        "simulated_mode": _is_simulated_mode(),
        "is_active": bool(row["is_active"]),
        "webhook_fail_closed": not bool(_cfg("ALLOW_UNSIGNED_WEBHOOKS", False)) or Config.is_production(),
        "last_validated_at": row["last_validated_at"],
        "last_success_at": row["last_success_at"],
        "last_webhook_at": row["last_webhook_at"],
        "last_validation_status": row["last_validation_status"],
        "last_validation_message": row["last_validation_message"],
        "webhook_url_path": f"/api/webhooks/whatsapp/{hospital_id}",
    }


def upsert_hospital_whatsapp_config(hospital_id, data, updated_by):
    """Save per-hospital encrypted WhatsApp credentials (never overwrites omitted secret fields).

    Saving credentials NEVER marks connection_status as 'connected' — explicit API
    verification is required.
    """
    with db_cursor() as cur:
        cur.execute("SELECT * FROM hospital_whatsapp_configs WHERE hospital_id = %s", (hospital_id,))
        existing = cur.fetchone()

    raw_version = (data.get("api_version") or (existing["api_version"] if existing else "v21.0")).strip()[:20]
    if not _API_VERSION_REGEX.match(raw_version):
        raise APIError("Graph API version must follow Meta's format, e.g., v21.0.", 400)
    api_version = raw_version

    waba_id = (
        (data.get("waba_id") or "").strip()[:100] or None
        if "waba_id" in data
        else (existing["waba_id"] if existing else None)
    )
    phone_number_id = (
        (data.get("phone_number_id") or "").strip()[:100] or None
        if "phone_number_id" in data
        else (existing["phone_number_id"] if existing else None)
    )
    is_active = bool(data["is_active"]) if "is_active" in data else (bool(existing["is_active"]) if existing else True)

    token_changed = bool(data.get("access_token") and str(data["access_token"]).strip())
    access_enc = encrypt_secret(data["access_token"]) if token_changed else (existing["access_token_encrypted"] if existing else None)

    secret_enc = existing["app_secret_encrypted"] if existing else None
    if data.get("app_secret") and str(data["app_secret"]).strip():
        secret_enc = encrypt_secret(data["app_secret"])

    verify_enc = existing["webhook_verify_token_encrypted"] if existing else None
    if data.get("webhook_verify_token") and str(data["webhook_verify_token"]).strip():
        verify_enc = encrypt_secret(data["webhook_verify_token"])

    core_changed = (
        existing is None
        or token_changed
        or api_version != (existing["api_version"] or "v21.0")
        or waba_id != existing["waba_id"]
        or phone_number_id != existing["phone_number_id"]
    )
    if core_changed:
        new_conn_status = "verification_required" if (phone_number_id and is_credential_set(access_enc) and is_active) else "not_configured"
        new_val_status = "verification_required"
        new_val_msg = "Credentials saved. Run Verify Connection to confirm Meta Cloud API access."
        new_display_phone = None
        new_verified_name = None
    else:
        new_conn_status = existing["connection_status"] if existing else "verification_required"
        if not is_active or not phone_number_id or not is_credential_set(access_enc):
            new_conn_status = "not_configured"
        new_val_status = existing["last_validation_status"]
        new_val_msg = existing["last_validation_message"]
        new_display_phone = existing["display_phone_number"]
        new_verified_name = existing["verified_name"]

    try:
        with db_cursor(commit=True) as cur:
            if phone_number_id:
                cur.execute(
                    "SELECT hospital_id FROM hospital_whatsapp_configs WHERE phone_number_id = %s AND hospital_id != %s LIMIT 1",
                    (phone_number_id, hospital_id),
                )
                if cur.fetchone():
                    raise APIError(
                        "This Phone Number ID is already registered to another hospital.",
                        409,
                    )

            if existing:
                cur.execute(
                    """
                    UPDATE hospital_whatsapp_configs
                    SET api_version = %s,
                        waba_id = %s,
                        phone_number_id = %s,
                        display_phone_number = %s,
                        verified_name = %s,
                        access_token_encrypted = %s,
                        app_secret_encrypted = %s,
                        webhook_verify_token_encrypted = %s,
                        is_active = %s,
                        connection_status = %s,
                        last_validation_status = %s,
                        last_validation_message = %s,
                        updated_by = %s
                    WHERE hospital_id = %s
                    """,
                    (
                        api_version,
                        waba_id,
                        phone_number_id,
                        new_display_phone,
                        new_verified_name,
                        access_enc,
                        secret_enc,
                        verify_enc,
                        is_active,
                        new_conn_status,
                        new_val_status,
                        new_val_msg,
                        updated_by,
                        hospital_id,
                    ),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO hospital_whatsapp_configs
                        (hospital_id, api_version, waba_id, phone_number_id,
                         access_token_encrypted, app_secret_encrypted, webhook_verify_token_encrypted,
                         is_active, connection_status, last_validation_status, last_validation_message, updated_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        hospital_id,
                        api_version,
                        waba_id,
                        phone_number_id,
                        access_enc,
                        secret_enc,
                        verify_enc,
                        is_active,
                        new_conn_status,
                        new_val_status,
                        new_val_msg,
                        updated_by,
                    ),
                )
    except IntegrityError as exc:
        raise APIError(
            "This Phone Number ID is already registered to another hospital.",
            409,
        ) from exc

    return get_hospital_whatsapp_status(hospital_id)


def remove_hospital_whatsapp_config(hospital_id):
    """Disconnect and delete the hospital's saved WhatsApp Cloud API configuration."""
    with db_cursor(commit=True) as cur:
        cur.execute(
            "DELETE FROM hospital_whatsapp_configs WHERE hospital_id = %s",
            (hospital_id,),
        )
        deleted = cur.rowcount
    return {"removed": bool(deleted), "config": get_hospital_whatsapp_status(hospital_id)}


def get_decrypted_hospital_credentials(hospital_id):
    """Internal server-only helper returning decrypted credentials for hospital_id (never expose via API)."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT api_version, waba_id, phone_number_id,
                   access_token_encrypted, app_secret_encrypted, webhook_verify_token_encrypted, is_active
            FROM hospital_whatsapp_configs
            WHERE hospital_id = %s
            LIMIT 1
            """,
            (hospital_id,),
        )
        row = cur.fetchone()

    if row:
        return {
            "source": "hospital",
            "api_version": row["api_version"] or "v21.0",
            "waba_id": row["waba_id"] or "",
            "phone_number_id": row["phone_number_id"] or "",
            "access_token": decrypt_secret(row["access_token_encrypted"]) or "",
            "app_secret": decrypt_secret(row["app_secret_encrypted"]) or "",
            "webhook_verify_token": decrypt_secret(row["webhook_verify_token_encrypted"]) or "",
            "is_active": bool(row["is_active"]),
        }

    # Global fallback only when explicitly set in env (keeps single-tenant dev/tests working)
    return {
        "source": "env",
        "api_version": _cfg("WHATSAPP_API_VERSION", "v21.0"),
        "waba_id": _cfg("WHATSAPP_BUSINESS_ACCOUNT_ID", ""),
        "phone_number_id": _cfg("WHATSAPP_PHONE_NUMBER_ID", ""),
        "access_token": _cfg("WHATSAPP_ACCESS_TOKEN", ""),
        "app_secret": _cfg("WHATSAPP_APP_SECRET", ""),
        "webhook_verify_token": _cfg("WHATSAPP_WEBHOOK_VERIFY_TOKEN", ""),
        "is_active": True,
    }


def resolve_hospital_id_by_phone_number_id(phone_number_id):
    """Map an incoming Meta webhook phone_number_id strictly to its owning hospital_id."""
    if not phone_number_id:
        return None
    with db_cursor() as cur:
        cur.execute(
            "SELECT hospital_id FROM hospital_whatsapp_configs WHERE phone_number_id = %s AND is_active = TRUE LIMIT 1",
            (str(phone_number_id).strip(),),
        )
        row = cur.fetchone()
    return int(row["hospital_id"]) if row else None


def _is_simulated_mode():
    app_cfg = current_app.config if has_app_context() else {}
    return Config.is_simulated_whatsapp(app_cfg)


def validate_hospital_whatsapp_config(hospital_id):
    """Verify WhatsApp credentials against Meta Graph API WITHOUT sending any message.

    Marks connection_status = 'connected' ONLY after real Meta API verification succeeds.
    Never fabricates a connected state in DEMO simulated mode.
    """
    if _is_simulated_mode():
        return {
            "valid": False,
            "simulated": True,
            "status": "simulated_demo_mode",
            "connection_status": get_hospital_whatsapp_status(hospital_id)["connection_status"],
            "message": (
                "DEMO mode is active (SIMULATED_WHATSAPP_DISPATCH=true). "
                "Real Meta Graph API verification is disabled; no connection status was fabricated."
            ),
            "config": get_hospital_whatsapp_status(hospital_id),
        }

    creds = get_decrypted_hospital_credentials(hospital_id)
    if creds["source"] != "hospital":
        raise APIError("Save your hospital's WhatsApp configuration before verifying.", 400)

    timeout = int(_cfg("WHATSAPP_API_TIMEOUT_SECONDS", 15))
    display_phone_number = None
    verified_name = None
    waba_name = None
    conn_status = "connection_failed"
    val_status = "invalid"
    message = ""

    if not creds["phone_number_id"] or not creds["access_token"]:
        conn_status = "not_configured"
        val_status = "incomplete"
        message = "Phone Number ID and Access Token are required before verifying."
    else:
        headers = {"Authorization": f"Bearer {creds['access_token']}"}
        phone_url = f"https://graph.facebook.com/{creds['api_version']}/{creds['phone_number_id']}"
        try:
            resp = requests.get(
                phone_url,
                headers=headers,
                params={"fields": "id,display_phone_number,verified_name"},
                timeout=timeout,
            )
            data = resp.json() if resp.content else {}
            if resp.status_code == 200 and data.get("id"):
                display_phone_number = (data.get("display_phone_number") or "")[:40] or None
                verified_name = (data.get("verified_name") or "")[:160] or None
                # Also verify WABA access when WABA ID is configured
                if creds["waba_id"]:
                    waba_url = f"https://graph.facebook.com/{creds['api_version']}/{creds['waba_id']}"
                    waba_resp = requests.get(
                        waba_url,
                        headers=headers,
                        params={"fields": "id,name"},
                        timeout=timeout,
                    )
                    waba_data = waba_resp.json() if waba_resp.content else {}
                    if waba_resp.status_code == 200 and waba_data.get("id"):
                        waba_name = waba_data.get("name") or waba_data.get("id")
                        conn_status = "connected"
                        val_status = "valid"
                        label = verified_name or display_phone_number or data.get("id")
                        message = f"Connected to Meta WhatsApp phone '{label}' (WABA: {waba_name})."
                    else:
                        conn_status, message = _classify_meta_error(waba_resp.status_code, waba_data)
                        val_status = conn_status
                        message = f"Phone verified, but WABA check failed: {message}"
                else:
                    conn_status = "connected"
                    val_status = "valid"
                    label = verified_name or display_phone_number or data.get("id")
                    message = f"Connected to Meta WhatsApp phone '{label}'. Add WABA ID to enable template sync."
            else:
                conn_status, message = _classify_meta_error(resp.status_code, data)
                val_status = conn_status
        except requests.RequestException:
            conn_status = "connection_failed"
            val_status = "network_error"
            message = "Could not reach Meta Graph API. Check internet connectivity or retry shortly."

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE hospital_whatsapp_configs
            SET connection_status = %s,
                display_phone_number = COALESCE(%s, display_phone_number),
                verified_name = COALESCE(%s, verified_name),
                last_validated_at = UTC_TIMESTAMP(),
                last_success_at = IF(%s = 'connected', UTC_TIMESTAMP(), last_success_at),
                last_validation_status = %s,
                last_validation_message = %s
            WHERE hospital_id = %s
            """,
            (
                conn_status,
                display_phone_number if conn_status == "connected" else None,
                verified_name if conn_status == "connected" else None,
                conn_status,
                val_status,
                message[:500],
                hospital_id,
            ),
        )

    return {
        "valid": conn_status == "connected",
        "status": val_status,
        "connection_status": conn_status,
        "message": message,
        "metadata": {
            "display_phone_number": display_phone_number,
            "verified_name": verified_name,
            "waba_name": waba_name,
        },
        "config": get_hospital_whatsapp_status(hospital_id),
    }


def send_test_whatsapp_message(
    hospital_id,
    to_phone,
    template_name="hello_world",
    language_code="en_US",
    body_parameters=None,
):
    """Send a controlled test template message strictly using hospital_id's verified credentials.

    Never fabricates delivery in DEMO mode and never claims sent if Meta rejected.
    """
    normalized_phone = normalize_phone_number(to_phone)
    clean_template = (template_name or "hello_world").strip()
    clean_lang = (language_code or "en_US").strip()

    if _is_simulated_mode():
        return {
            "success": False,
            "simulated": True,
            "sent_via_meta": False,
            "recipient_masked": _mask_phone(normalized_phone),
            "message": (
                "DEMO mode is active — no real WhatsApp test message was sent. "
                "Disable SIMULATED_WHATSAPP_DISPATCH with live Meta credentials to test real delivery."
            ),
        }

    status = get_hospital_whatsapp_status(hospital_id)
    if not status["configured"]:
        raise APIError(
            "Configure and enable your hospital's WhatsApp credentials before sending a test message.",
            400,
        )
    if status["connection_status"] != "connected":
        raise APIError(
            "Verify your WhatsApp connection first (status must be Connected) before sending a test message.",
            400,
        )

    result = send_template_message(
        to_phone=normalized_phone,
        template_name=clean_template,
        language_code=clean_lang,
        body_parameters=body_parameters or [],
        hospital_id=hospital_id,
        max_retries=0,
    )

    # Record safe outbound test log without exposing tokens or secrets
    safe_log = {
        "template_name": clean_template,
        "language_code": clean_lang,
        "recipient_masked": _mask_phone(normalized_phone),
        "success": bool(result.get("success")),
        "error_code": result.get("error_code"),
        "error_message": result.get("error_message"),
    }
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO message_logs
                (hospital_id, whatsapp_message_id, direction, event_type, status, payload_json)
            VALUES (%s, %s, 'outbound', 'test_message', %s, %s)
            """,
            (
                hospital_id,
                result.get("message_id"),
                "sent" if result.get("success") else "failed",
                json.dumps(safe_log),
            ),
        )
        if result.get("success"):
            cur.execute(
                "UPDATE hospital_whatsapp_configs SET last_success_at = UTC_TIMESTAMP() WHERE hospital_id = %s",
                (hospital_id,),
            )

    if result.get("success"):
        return {
            "success": True,
            "simulated": False,
            "sent_via_meta": True,
            "message_id": result.get("message_id"),
            "recipient_masked": _mask_phone(normalized_phone),
            "message": "Test message accepted by Meta Cloud API. Actual delivery/read status will arrive via webhook.",
        }

    return {
        "success": False,
        "simulated": False,
        "sent_via_meta": False,
        "error_code": result.get("error_code"),
        "recipient_masked": _mask_phone(normalized_phone),
        "message": result.get("error_message") or "Meta rejected the test message.",
    }


def record_webhook_activity(hospital_id):
    """Record latest verified webhook receipt timestamp for a hospital."""
    if hospital_id is None:
        return
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE hospital_whatsapp_configs SET last_webhook_at = UTC_TIMESTAMP() WHERE hospital_id = %s",
            (int(hospital_id),),
        )


def get_platform_whatsapp_health():
    """Return limited integration health for Platform Admin (NO tokens, secrets, contacts, or messages)."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT h.id AS hospital_id,
                   h.official_name,
                   h.verification_status,
                   c.is_active,
                   c.phone_number_id,
                   c.access_token_encrypted,
                   c.app_secret_encrypted,
                   c.webhook_verify_token_encrypted,
                   c.connection_status,
                   c.last_validation_status,
                   c.last_validated_at,
                   c.last_success_at,
                   c.last_webhook_at
            FROM hospitals h
            LEFT JOIN hospital_whatsapp_configs c ON c.hospital_id = h.id
            ORDER BY h.official_name ASC
            """
        )
        rows = cur.fetchall()

    results = []
    for row in rows:
        has_config = bool(row["phone_number_id"] and is_credential_set(row["access_token_encrypted"]) and row["is_active"])
        conn_status = _derive_connection_status(row) if row["phone_number_id"] or row["access_token_encrypted"] else "not_configured"
        results.append({
            "hospital_id": row["hospital_id"],
            "official_name": row["official_name"],
            "hospital_status": row["verification_status"],
            "configured": has_config,
            "webhook_configured": bool(
                is_credential_set(row["app_secret_encrypted"])
                and is_credential_set(row["webhook_verify_token_encrypted"])
            ),
            "connection_status": conn_status,
            "last_validated_at": row["last_validated_at"],
            "last_success_at": row["last_success_at"],
            "last_webhook_at": row["last_webhook_at"],
        })
    return results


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
    """Build an official Meta WhatsApp Business Cloud API template message payload."""
    components = []
    if header_parameters:
        components.append({
            "type": "header",
            "parameters": [{"type": "text", "text": str(value)} for value in header_parameters],
        })
    if body_parameters:
        components.append({
            "type": "body",
            "parameters": [{"type": "text", "text": str(value)} for value in body_parameters],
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
    hospital_id=None,
    max_retries=None,
    backoff_seconds=None,
):
    """Send a template message via Meta WhatsApp Cloud API using hospital-specific credentials."""
    payload = build_template_payload(
        to_phone=to_phone,
        template_name=template_name,
        language_code=language_code,
        body_parameters=body_parameters,
        header_parameters=header_parameters,
    )

    if _is_simulated_mode():
        sim_id = f"demo_sim_{uuid.uuid4().hex[:20]}"
        return {
            "success": True,
            "simulated": True,
            "configured": True,
            "permanent": False,
            "attempts": 1,
            "message_id": sim_id,
            "error_code": None,
            "error_message": None,
            "payload": payload,
            "response": {
                "simulated": True,
                "mode": "demo",
                "message_id": sim_id,
                "note": "Simulated dispatch only — Meta WhatsApp Cloud API was NOT called.",
            },
        }

    if hospital_id is not None:
        creds = get_decrypted_hospital_credentials(hospital_id)
        phone_number_id = creds["phone_number_id"]
        access_token = creds["access_token"]
        api_version = creds["api_version"]
        active = creds["is_active"]
    else:
        phone_number_id = _cfg("WHATSAPP_PHONE_NUMBER_ID", "")
        access_token = _cfg("WHATSAPP_ACCESS_TOKEN", "")
        api_version = _cfg("WHATSAPP_API_VERSION", "v21.0")
        active = True

    timeout = int(_cfg("WHATSAPP_API_TIMEOUT_SECONDS", 15))
    retries = int(_cfg("CAMPAIGN_DISPATCH_MAX_RETRIES", 2) if max_retries is None else max_retries)
    backoff = float(_cfg("CAMPAIGN_DISPATCH_BACKOFF_SECONDS", 0.5) if backoff_seconds is None else backoff_seconds)

    if not active or not phone_number_id or not access_token:
        return {
            "success": False,
            "configured": False,
            "permanent": True,
            "attempts": 0,
            "message_id": None,
            "error_code": "WHATSAPP_NOT_CONFIGURED",
            "error_message": "Hospital WhatsApp Cloud API credentials are not configured or disabled.",
            "payload": payload,
        }

    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }

    last_error = None
    attempts = 0
    permanent = False
    for attempt in range(retries + 1):
        attempts = attempt + 1
        try:
            response = requests.post(url, json=payload, headers=headers, timeout=timeout)
            resp_data = response.json() if response.content else {}
        except requests.ReadTimeout:
            # Ambiguous outcome: request left client and may have been accepted by Meta.
            # NEVER blindly retry to avoid duplicate WhatsApp messages!
            return {
                "success": False,
                "configured": True,
                "permanent": False,
                "ambiguous": True,
                "attempts": attempts,
                "message_id": None,
                "error_code": "AMBIGUOUS_TIMEOUT",
                "error_message": (
                    "Read timeout waiting for Meta Cloud API response. The message may already have been accepted; "
                    "verify delivery logs before retrying to avoid duplicates."
                ),
                "payload": payload,
            }
        except requests.RequestException as exc:
            last_error = ("NETWORK_ERROR", f"Failed to reach Meta WhatsApp Cloud API: {exc}", {})
            permanent = False
            if attempt < retries:
                time.sleep(backoff * (2 ** attempt))
                continue
            return {
                "success": False,
                "configured": True,
                "permanent": False,
                "ambiguous": False,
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
                "permanent": False,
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

        if response.status_code in _RETRYABLE_STATUS_CODES:
            permanent = False
            if attempt < retries:
                time.sleep(backoff * (2 ** attempt))
                continue
            break

        permanent = True
        break

    return {
        "success": False,
        "configured": True,
        "permanent": permanent,
        "attempts": attempts,
        "message_id": None,
        "error_code": last_error[0],
        "error_message": last_error[1],
        "payload": payload,
        "response": last_error[2],
    }


def sync_templates_from_meta(hospital_id, admin_id):
    """Fetch approved/pending templates from the hospital's Meta WABA API and upsert locally."""
    if _is_simulated_mode():
        raise APIError(
            "Template sync from Meta is disabled in DEMO simulated mode. "
            "Use the seeded demo templates or add templates manually.",
            400,
        )
    creds = get_decrypted_hospital_credentials(hospital_id)
    if not creds["waba_id"] or not creds["access_token"]:
        raise APIError(
            "Configure WhatsApp Business Account ID and Access Token for your hospital before syncing templates.",
            400,
        )

    url = f"https://graph.facebook.com/{creds['api_version']}/{creds['waba_id']}/message_templates"
    headers = {"Authorization": f"Bearer {creds['access_token']}"}

    try:
        response = requests.get(url, headers=headers, params={"limit": 100}, timeout=int(_cfg("WHATSAPP_API_TIMEOUT_SECONDS", 15)))
        data = response.json() if response.content else {}
    except requests.RequestException as exc:
        raise APIError(f"Failed to contact Meta Graph API: {exc}", 502) from exc

    if response.status_code != 200:
        conn_status, friendly = _classify_meta_error(response.status_code, data)
        if conn_status == "token_invalid":
            with db_cursor(commit=True) as cur:
                cur.execute(
                    """
                    UPDATE hospital_whatsapp_configs
                    SET connection_status = 'token_invalid',
                        last_validation_status = 'token_invalid',
                        last_validation_message = %s
                    WHERE hospital_id = %s
                    """,
                    (friendly[:500], hospital_id),
                )
        http_code = 429 if response.status_code == 429 else 502
        raise APIError(f"Meta template sync failed: {friendly}", http_code)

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
                     meta_template_id, template_origin, approval_status, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'meta_synced', %s, %s)
                ON DUPLICATE KEY UPDATE
                    category = VALUES(category),
                    header_text = VALUES(header_text),
                    body_text = VALUES(body_text),
                    footer_text = VALUES(footer_text),
                    variable_count = VALUES(variable_count),
                    header_variable_count = VALUES(header_variable_count),
                    body_variable_count = VALUES(body_variable_count),
                    meta_template_id = VALUES(meta_template_id),
                    template_origin = 'meta_synced',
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
                    status if status in {"APPROVED", "PENDING", "SUBMITTED", "REJECTED", "PAUSED", "DISABLED", "DRAFT"} else "PENDING",
                    admin_id,
                ),
            )
            synced_count += 1

    return {"synced_count": synced_count}


def submit_template_to_meta(hospital_id, template_id):
    """Submit a local hospital template to Meta Graph API for approval.

    Never fabricates submission or approval in demo/unconfigured mode.
    """
    from services.template_service import get_template_by_id

    if _is_simulated_mode():
        raise APIError(
            "Submitting templates to Meta is disabled in DEMO simulated mode. "
            "No request was sent to Meta and template status was not changed.",
            400,
        )

    creds = get_decrypted_hospital_credentials(hospital_id)
    if not creds["waba_id"] or not creds["access_token"]:
        raise APIError(
            "Configure your hospital's WhatsApp Business Account ID and Access Token before submitting templates to Meta.",
            400,
        )

    tpl = get_template_by_id(hospital_id, template_id)
    components = []
    if tpl.get("header_text"):
        components.append({"type": "HEADER", "format": "TEXT", "text": tpl["header_text"]})
    components.append({"type": "BODY", "text": tpl["body_text"]})
    if tpl.get("footer_text"):
        components.append({"type": "FOOTER", "text": tpl["footer_text"]})
    if tpl.get("buttons"):
        meta_buttons = []
        for b in tpl["buttons"]:
            b_type = b.get("type")
            if b_type == "URL":
                meta_buttons.append({"type": "URL", "text": b["text"], "url": b["url"]})
            elif b_type == "PHONE_NUMBER":
                meta_buttons.append({"type": "PHONE_NUMBER", "text": b["text"], "phone_number": b["phone_number"]})
            else:
                meta_buttons.append({"type": "QUICK_REPLY", "text": b["text"]})
        components.append({"type": "BUTTONS", "buttons": meta_buttons})

    url = f"https://graph.facebook.com/{creds['api_version']}/{creds['waba_id']}/message_templates"
    headers = {
        "Authorization": f"Bearer {creds['access_token']}",
        "Content-Type": "application/json",
    }
    payload = {
        "name": tpl["name"],
        "language": tpl["language_code"],
        "category": tpl["category"],
        "components": components,
    }
    try:
        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=int(_cfg("WHATSAPP_API_TIMEOUT_SECONDS", 15)),
        )
        data = response.json() if response.content else {}
    except requests.RequestException as exc:
        raise APIError(f"Failed to contact Meta Graph API: {exc}", 502) from exc

    if response.status_code not in {200, 201}:
        err_msg = data.get("error", {}).get("message") or f"Meta API returned HTTP {response.status_code}"
        raise APIError(f"Meta template submission failed: {err_msg}", 502)

    meta_id = str(data.get("id") or "") or None
    meta_status = str(data.get("status") or "SUBMITTED").strip().upper()
    if meta_status not in {"SUBMITTED", "PENDING", "APPROVED", "REJECTED", "PAUSED", "DISABLED"}:
        meta_status = "SUBMITTED"

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE whatsapp_templates
            SET meta_template_id = COALESCE(%s, meta_template_id),
                approval_status = %s
            WHERE id = %s AND hospital_id = %s
            """,
            (meta_id, meta_status, template_id, hospital_id),
        )
    return get_template_by_id(hospital_id, template_id)


def verify_webhook_signature(raw_body, signature_header, app_secret=None):
    """Verify Meta X-Hub-Signature-256 header strictly (fail-closed by default)."""
    if app_secret is None:
        app_secret = str(_cfg("WHATSAPP_APP_SECRET", "") or "").strip()
    else:
        app_secret = str(app_secret).strip()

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
