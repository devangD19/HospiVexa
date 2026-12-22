import hashlib
import hmac
import logging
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

logger = logging.getLogger(__name__)
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def _cfg(name, default=None):
    if has_app_context() and name in current_app.config:
        return current_app.config[name]
    return getattr(Config, name, default)


def get_hospital_whatsapp_status(hospital_id):
    """Return non-secret WhatsApp config metadata strictly for hospital_id (NEVER returns tokens)."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT api_version, waba_id, phone_number_id,
                   access_token_encrypted, app_secret_encrypted, webhook_verify_token_encrypted,
                   is_active, last_validated_at, last_validation_status, last_validation_message,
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
            "has_phone_number_id": False,
            "has_business_account_id": False,
            "has_access_token": False,
            "has_app_secret": False,
            "has_webhook_verify_token": False,
            "configured": False,
            "simulated_mode": _is_simulated_mode(),
            "is_active": False,
            "webhook_fail_closed": True,
            "last_validated_at": None,
            "last_validation_status": None,
            "last_validation_message": None,
            "webhook_url_path": f"/api/webhooks/whatsapp/{hospital_id}",
        }

    has_phone = bool(row["phone_number_id"])
    has_token = is_credential_set(row["access_token_encrypted"])
    return {
        "source": "hospital",
        "api_version": row["api_version"] or "v21.0",
        "waba_id": row["waba_id"] or "",
        "phone_number_id": row["phone_number_id"] or "",
        "has_phone_number_id": has_phone,
        "has_business_account_id": bool(row["waba_id"]),
        "has_access_token": has_token,
        "has_app_secret": is_credential_set(row["app_secret_encrypted"]),
        "has_webhook_verify_token": is_credential_set(row["webhook_verify_token_encrypted"]),
        "configured": bool(has_phone and has_token and row["is_active"]),
        "simulated_mode": _is_simulated_mode(),
        "is_active": bool(row["is_active"]),
        "webhook_fail_closed": not bool(_cfg("ALLOW_UNSIGNED_WEBHOOKS", False)) or Config.is_production(),
        "last_validated_at": row["last_validated_at"],
        "last_validation_status": row["last_validation_status"],
        "last_validation_message": row["last_validation_message"],
        "webhook_url_path": f"/api/webhooks/whatsapp/{hospital_id}",
    }


def upsert_hospital_whatsapp_config(hospital_id, data, updated_by):
    """Save per-hospital encrypted WhatsApp credentials (never overwrites omitted secret fields)."""
    with db_cursor() as cur:
        cur.execute("SELECT * FROM hospital_whatsapp_configs WHERE hospital_id = %s", (hospital_id,))
        existing = cur.fetchone()

    api_version = (data.get("api_version") or (existing["api_version"] if existing else "v21.0")).strip()[:20]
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

    access_enc = existing["access_token_encrypted"] if existing else None
    if data.get("access_token") and str(data["access_token"]).strip():
        access_enc = encrypt_secret(data["access_token"])

    secret_enc = existing["app_secret_encrypted"] if existing else None
    if data.get("app_secret") and str(data["app_secret"]).strip():
        secret_enc = encrypt_secret(data["app_secret"])

    verify_enc = existing["webhook_verify_token_encrypted"] if existing else None
    if data.get("webhook_verify_token") and str(data["webhook_verify_token"]).strip():
        verify_enc = encrypt_secret(data["webhook_verify_token"])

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
                        access_token_encrypted = %s,
                        app_secret_encrypted = %s,
                        webhook_verify_token_encrypted = %s,
                        is_active = %s,
                        updated_by = %s
                    WHERE hospital_id = %s
                    """,
                    (
                        api_version,
                        waba_id,
                        phone_number_id,
                        access_enc,
                        secret_enc,
                        verify_enc,
                        is_active,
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
                         is_active, updated_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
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
                        updated_by,
                    ),
                )
    except IntegrityError as exc:
        raise APIError(
            "This Phone Number ID is already registered to another hospital.",
            409,
        ) from exc

    return get_hospital_whatsapp_status(hospital_id)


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
    """Validate WhatsApp configuration WITHOUT sending any real WhatsApp message."""
    if _is_simulated_mode():
        return {
            "valid": False,
            "simulated": True,
            "status": "simulated_demo_mode",
            "message": (
                "DEMO mode is active (SIMULATED_WHATSAPP_DISPATCH=true). "
                "Real Meta Graph API validation is disabled; campaigns run as simulated sends."
            ),
            "config": get_hospital_whatsapp_status(hospital_id),
        }

    creds = get_decrypted_hospital_credentials(hospital_id)
    if creds["source"] != "hospital":
        raise APIError("Save your hospital's WhatsApp configuration before validating.", 400)

    if not creds["phone_number_id"] or not creds["access_token"]:
        status = "incomplete"
        message = "Phone Number ID and Access Token are required."
    else:
        url = f"https://graph.facebook.com/{creds['api_version']}/{creds['phone_number_id']}"
        try:
            resp = requests.get(
                url,
                headers={"Authorization": f"Bearer {creds['access_token']}"},
                params={"fields": "id,display_phone_number,verified_name"},
                timeout=int(_cfg("WHATSAPP_API_TIMEOUT_SECONDS", 15)),
            )
            data = resp.json() if resp.content else {}
            if resp.status_code == 200 and data.get("id"):
                status = "valid"
                name = data.get("verified_name") or data.get("display_phone_number") or data.get("id")
                message = f"Verified read-only connection to Meta phone number: {name}"
            else:
                status = "invalid"
                err = data.get("error", {}).get("message") or f"Meta API returned HTTP {resp.status_code}"
                message = f"Meta validation failed: {err}"
        except requests.RequestException as exc:
            status = "network_error"
            message = f"Could not reach Meta Graph API: {exc}"

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE hospital_whatsapp_configs
            SET last_validated_at = UTC_TIMESTAMP(),
                last_validation_status = %s,
                last_validation_message = %s
            WHERE hospital_id = %s
            """,
            (status, message[:500], hospital_id),
        )

    return {
        "valid": status == "valid",
        "status": status,
        "message": message,
        "config": get_hospital_whatsapp_status(hospital_id),
    }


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
