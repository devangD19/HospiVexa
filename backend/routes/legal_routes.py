from flask import Blueprint, g, jsonify, request

from services.auth_service import require_auth
from services.legal_service import (
    accept_legal_document,
    get_active_legal_document,
    list_active_legal_documents,
    list_user_acceptances,
)
from services.validation import validate_required_fields

legal_bp = Blueprint("legal", __name__, url_prefix="/api/legal")


@legal_bp.route("/documents", methods=["GET"])
def get_legal_documents():
    """Public endpoint returning active legal documents (flagged as draft until counsel review)."""
    return jsonify({"documents": list_active_legal_documents()}), 200


@legal_bp.route("/documents/<document_type>", methods=["GET"])
def get_single_legal_document(document_type):
    """Public endpoint returning the active version of a specific legal document."""
    return jsonify({"document": get_active_legal_document(document_type)}), 200


@legal_bp.route("/accept", methods=["POST"])
@require_auth()
def record_acceptance():
    """Record explicit renewed acceptance of an active legal document version."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["document_type"])
    acceptance = accept_legal_document(
        user_id=g.current_admin["id"],
        hospital_id=g.current_admin.get("hospital_id"),
        document_type=data["document_type"].strip().lower(),
        ip_address=request.remote_addr,
    )
    return jsonify({"message": "Legal acceptance recorded.", "acceptance": acceptance}), 201


@legal_bp.route("/acceptances", methods=["GET"])
@require_auth()
def get_my_acceptances():
    """Return legal acceptance history for the signed-in user."""
    records = list_user_acceptances(
        user_id=g.current_admin["id"],
        hospital_id=g.current_admin.get("hospital_id"),
    )
    return jsonify({"acceptances": records}), 200
