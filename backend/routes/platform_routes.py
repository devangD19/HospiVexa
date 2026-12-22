from flask import Blueprint, g, jsonify, request, send_file

from services.analytics_service import get_platform_analytics, list_platform_audit_logs
from services.audit_service import log_admin_action
from services.auth_service import require_platform_admin
from services.errors import APIError
from services.hospital_service import (
    get_hospital_detail,
    get_hospital_document_file,
    list_hospitals_for_platform,
    update_hospital_verification_status,
)
from services.validation import parse_pagination
from services.whatsapp_service import get_platform_whatsapp_health

platform_bp = Blueprint("platform", __name__, url_prefix="/api/platform")


@platform_bp.route("/hospitals", methods=["GET"])
@require_platform_admin()
def platform_list_hospitals():
    """List registered hospitals and verification status counts (no patient records)."""
    result = list_hospitals_for_platform(
        status=request.args.get("status"),
        search=request.args.get("search"),
    )
    return jsonify(result), 200


@platform_bp.route("/hospitals/<int:hospital_id>", methods=["GET"])
@require_platform_admin()
def platform_get_hospital(hospital_id):
    """Inspect a hospital profile, document metadata, and verification audit trail."""
    hospital = get_hospital_detail(hospital_id)
    return jsonify({"hospital": hospital}), 200


@platform_bp.route("/hospitals/<int:hospital_id>/status", methods=["PATCH"])
@require_platform_admin()
def platform_update_hospital_status(hospital_id):
    """Approve, reject, suspend, or request additional info for a hospital application."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    hospital = update_hospital_verification_status(
        hospital_id=hospital_id,
        reviewer_id=g.current_admin["id"],
        new_status=data.get("status"),
        reason=data.get("reason"),
        review_notes=data.get("review_notes"),
    )
    log_admin_action(
        g.current_admin["id"],
        "platform.hospital_status_updated",
        resource_type="hospital",
        resource_id=hospital_id,
        details={"new_status": hospital["verification_status"]},
    )
    return jsonify({
        "message": f"Hospital status updated to '{hospital['verification_status']}'.",
        "hospital": hospital,
    }), 200


@platform_bp.route("/hospitals/<int:hospital_id>/documents/<int:doc_id>/download", methods=["GET"])
@require_platform_admin()
def platform_download_document(hospital_id, doc_id):
    """Securely download a hospital's submitted verification document for review."""
    doc, file_path = get_hospital_document_file(hospital_id, doc_id)
    log_admin_action(
        g.current_admin["id"],
        "platform.document_downloaded",
        resource_type="hospital_document",
        resource_id=doc_id,
        details={"hospital_id": hospital_id},
    )
    resp = send_file(
        file_path,
        mimetype=doc["mime_type"],
        as_attachment=True,
        download_name=doc["original_filename"],
    )
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@platform_bp.route("/whatsapp-health", methods=["GET"])
@require_platform_admin()
def platform_whatsapp_health():
    """Return limited WhatsApp integration health per hospital (NO tokens, secrets, or contacts)."""
    return jsonify({"hospitals": get_platform_whatsapp_health()}), 200


@platform_bp.route("/analytics", methods=["GET"])
@require_platform_admin()
def platform_analytics():
    """Return strictly aggregated platform-wide and hospital-wise analytics (no patient PII)."""
    return jsonify(
        get_platform_analytics(
            date_from=request.args.get("date_from"),
            date_to=request.args.get("date_to"),
            days=request.args.get("days"),
            search=request.args.get("search"),
            status=request.args.get("status"),
        )
    ), 200


@platform_bp.route("/audit-logs", methods=["GET"])
@require_platform_admin()
def platform_audit_logs():
    """Return paginated, sanitized audit logs for Platform Admin security monitoring."""
    page, limit, offset = parse_pagination(request.args)
    return jsonify(
        list_platform_audit_logs(
            search=request.args.get("search"),
            category=request.args.get("category"),
            date_from=request.args.get("date_from"),
            date_to=request.args.get("date_to"),
            page=page,
            limit=limit,
            offset=offset,
        )
    ), 200
