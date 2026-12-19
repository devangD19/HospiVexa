from flask import Blueprint, g, jsonify, request

from config.settings import Config
from services.auth_service import require_hospital_access
from services.validation import normalize_phone_number, validate_required_fields
from services.whatsapp_service import build_template_payload, sync_templates_from_meta

whatsapp_bp = Blueprint("whatsapp", __name__, url_prefix="/api/whatsapp")


@whatsapp_bp.route("/status", methods=["GET"])
@require_hospital_access(allow_unverified=True)
def whatsapp_status():
    """Report Meta WhatsApp Business Cloud API configuration status without exposing secrets."""
    return jsonify({
        "api_version": Config.WHATSAPP_API_VERSION,
        "configured": Config.is_whatsapp_configured(),
        "has_phone_number_id": bool(Config.WHATSAPP_PHONE_NUMBER_ID),
        "has_business_account_id": bool(Config.WHATSAPP_BUSINESS_ACCOUNT_ID),
        "has_access_token": bool(Config.WHATSAPP_ACCESS_TOKEN),
        "has_webhook_verify_token": bool(Config.WHATSAPP_WEBHOOK_VERIFY_TOKEN),
        "has_app_secret": bool(Config.WHATSAPP_APP_SECRET),
        "webhook_fail_closed": not Config.ALLOW_UNSIGNED_WEBHOOKS or Config.is_production(),
    }), 200


@whatsapp_bp.route("/sync-templates", methods=["POST"])
@require_hospital_access(roles=["admin"])
def sync_templates():
    """Sync templates from Meta WhatsApp Business Account."""
    result = sync_templates_from_meta(hospital_id=g.hospital_id, admin_id=g.current_admin["id"])
    return jsonify({
        "message": f"Synced {result['synced_count']} template(s) from Meta.",
        **result,
    }), 200


@whatsapp_bp.route("/preview-payload", methods=["POST"])
@require_hospital_access()
def preview_api_payload():
    """Inspect the exact Meta Cloud API JSON payload that would be transmitted."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["to_phone", "template_name"])
    phone = normalize_phone_number(data["to_phone"])
    payload = build_template_payload(
        to_phone=phone,
        template_name=data["template_name"].strip(),
        language_code=(data.get("language_code") or "en").strip(),
        body_parameters=data.get("body_parameters") or [],
        header_parameters=data.get("header_parameters") or [],
    )
    return jsonify({"payload": payload}), 200
