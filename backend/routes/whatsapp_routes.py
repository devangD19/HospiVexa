from flask import Blueprint, g, jsonify, request

from services.audit_service import log_admin_action
from services.auth_service import require_hospital_access
from services.errors import APIError
from services.validation import normalize_phone_number, validate_required_fields
from services.whatsapp_service import (
    build_template_payload,
    get_hospital_whatsapp_status,
    sync_templates_from_meta,
    upsert_hospital_whatsapp_config,
    validate_hospital_whatsapp_config,
)

whatsapp_bp = Blueprint("whatsapp", __name__, url_prefix="/api/whatsapp")


@whatsapp_bp.route("/status", methods=["GET"])
@require_hospital_access(allow_unverified=True)
def whatsapp_status():
    """Return hospital-specific Meta Cloud API status WITHOUT exposing secrets."""
    return jsonify(get_hospital_whatsapp_status(g.hospital_id)), 200


@whatsapp_bp.route("/config", methods=["GET"])
@require_hospital_access(roles=["admin"])
def get_config():
    """Return non-secret hospital WhatsApp configuration metadata."""
    return jsonify({"config": get_hospital_whatsapp_status(g.hospital_id)}), 200


@whatsapp_bp.route("/config", methods=["PUT"])
@require_hospital_access(roles=["admin"])
def save_config():
    """Create or update encrypted WhatsApp Cloud API credentials for the caller's hospital."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    config = upsert_hospital_whatsapp_config(g.hospital_id, data, updated_by=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "whatsapp.config_updated",
        resource_type="hospital_whatsapp_config",
        resource_id=g.hospital_id,
        details={
            "hospital_id": g.hospital_id,
            "has_access_token": config["has_access_token"],
            "has_app_secret": config["has_app_secret"],
            "is_active": config["is_active"],
        },
    )
    return jsonify({"message": "WhatsApp configuration saved securely.", "config": config}), 200


@whatsapp_bp.route("/config/validate", methods=["POST"])
@require_hospital_access(roles=["admin"])
def validate_config():
    """Perform a safe read-only check against Meta Graph API (never sends a message)."""
    result = validate_hospital_whatsapp_config(g.hospital_id)
    log_admin_action(
        g.current_admin["id"],
        "whatsapp.config_validated",
        resource_type="hospital_whatsapp_config",
        resource_id=g.hospital_id,
        details={"hospital_id": g.hospital_id, "status": result["status"]},
    )
    return jsonify(result), 200


@whatsapp_bp.route("/sync-templates", methods=["POST"])
@require_hospital_access(roles=["admin"])
def sync_templates():
    """Sync templates from the hospital's Meta WhatsApp Business Account."""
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
