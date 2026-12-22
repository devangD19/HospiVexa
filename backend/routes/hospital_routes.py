from flask import Blueprint, g, jsonify, request, send_file

from services.audit_service import log_admin_action
from services.auth_service import require_hospital_access
from services.errors import APIError
from services.hospital_service import (
    get_hospital_detail,
    get_hospital_document_file,
    list_hospital_documents,
    register_hospital,
    replace_hospital_document,
    save_hospital_document,
    update_hospital_profile,
)
from services.rate_limiter import rate_limit

hospital_bp = Blueprint("hospitals", __name__, url_prefix="/api/hospitals")


@hospital_bp.route("/register", methods=["POST"])
@rate_limit("hospital_register", 10, 600)
def public_register_hospital():
    """Public hospital self-registration (creates pending unverified hospital + email token)."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    result = register_hospital(data, ip_address=request.remote_addr)
    log_admin_action(
        result["admin"]["id"],
        "hospital.registered",
        resource_type="hospital",
        resource_id=result["hospital"]["id"],
        details={"official_name": result["hospital"]["official_name"]},
    )
    return jsonify({
        "message": "Hospital registration submitted. Complete email verification, profile details, and document uploads.",
        **result,
    }), 201


@hospital_bp.route("/me", methods=["GET"])
@require_hospital_access(allow_unverified=True)
def get_my_hospital():
    """Return the authenticated hospital's profile, document metadata, and verification status."""
    hospital = get_hospital_detail(g.hospital_id)
    return jsonify({"hospital": hospital}), 200


@hospital_bp.route("/profile", methods=["PUT"])
@require_hospital_access(roles=["admin"], allow_unverified=True)
def save_my_hospital_profile():
    """Save or submit Sections A, B, C, and D of the hospital profile wizard."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    hospital = update_hospital_profile(g.hospital_id, data)
    log_admin_action(
        g.current_admin["id"],
        "hospital.profile_updated",
        resource_type="hospital",
        resource_id=g.hospital_id,
        details={"submit_for_review": bool(data.get("submit_for_review"))},
    )
    return jsonify({"message": "Hospital profile saved.", "hospital": hospital}), 200


@hospital_bp.route("/documents", methods=["GET"])
@require_hospital_access(allow_unverified=True)
def get_own_documents():
    """List uploaded private document metadata strictly belonging to the caller's hospital."""
    return jsonify({"documents": list_hospital_documents(g.hospital_id)}), 200


@hospital_bp.route("/documents", methods=["POST"])
@require_hospital_access(roles=["admin"], allow_unverified=True)
def upload_document():
    """Upload a verification document into private non-public storage."""
    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        raise APIError("Please attach a file in the 'file' field.", 400)
    doc_type = request.form.get("document_type") or ""
    doc = save_hospital_document(
        hospital_id=g.hospital_id,
        uploaded_by=g.current_admin["id"],
        document_type=doc_type,
        raw_filename=uploaded.filename,
        file_bytes=uploaded.read(),
    )
    log_admin_action(
        g.current_admin["id"],
        "hospital.document_uploaded",
        resource_type="hospital_document",
        resource_id=doc["id"],
        hospital_id=g.hospital_id,
        details={"hospital_id": g.hospital_id, "document_type": doc["document_type"]},
    )
    return jsonify({"message": "Document uploaded securely.", "document": doc}), 201


@hospital_bp.route("/documents/<int:doc_id>", methods=["PUT"])
@require_hospital_access(roles=["admin"], allow_unverified=True)
def replace_document(doc_id):
    """Replace an existing private hospital document belonging strictly to the caller's hospital."""
    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        raise APIError("Please attach a replacement file in the 'file' field.", 400)
    doc_type = request.form.get("document_type") or None
    doc = replace_hospital_document(
        hospital_id=g.hospital_id,
        doc_id=doc_id,
        uploaded_by=g.current_admin["id"],
        raw_filename=uploaded.filename,
        file_bytes=uploaded.read(),
        document_type=doc_type,
    )
    log_admin_action(
        g.current_admin["id"],
        "hospital.document_replaced",
        resource_type="hospital_document",
        resource_id=doc["id"],
        hospital_id=g.hospital_id,
        details={"hospital_id": g.hospital_id, "document_type": doc["document_type"]},
    )
    return jsonify({"message": "Document replaced securely.", "document": doc}), 200


@hospital_bp.route("/documents/<int:doc_id>/download", methods=["GET"])
@require_hospital_access(roles=["admin"], allow_unverified=True)
def download_own_document(doc_id):
    """Download an uploaded verification document strictly belonging to the caller's hospital."""
    doc, file_path = get_hospital_document_file(g.hospital_id, doc_id)
    resp = send_file(
        file_path,
        mimetype=doc["mime_type"],
        as_attachment=True,
        download_name=doc["original_filename"],
    )
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp
