from flask import Blueprint, g, jsonify, request

from services.auth_service import require_hospital_access
from services.errors import APIError
from services.segment_service import (
    create_segment,
    delete_segment,
    get_segment_by_id,
    list_segments,
    preview_segment_audience,
    update_segment,
)
from services.validation import validate_required_fields

segment_bp = Blueprint("segments", __name__, url_prefix="/api/segments")


@segment_bp.route("", methods=["GET"])
@require_hospital_access()
def get_segments():
    return jsonify({"segments": list_segments(g.hospital_id)}), 200


@segment_bp.route("/preview", methods=["POST"])
@require_hospital_access()
def preview_segment():
    data = request.get_json(silent=True) or {}
    rules = data.get("filter_rules") if isinstance(data, dict) else {}
    return jsonify(preview_segment_audience(g.hospital_id, rules or {})), 200


@segment_bp.route("", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def add_segment():
    data = request.get_json(silent=True)
    validate_required_fields(data, ["name"])
    seg = create_segment(g.hospital_id, data, admin_id=g.current_admin["id"])
    return jsonify({"message": "Segment created.", "segment": seg}), 201


@segment_bp.route("/<int:segment_id>", methods=["GET"])
@require_hospital_access()
def get_segment(segment_id):
    seg = get_segment_by_id(g.hospital_id, segment_id)
    return jsonify({"segment": seg, "preview": preview_segment_audience(g.hospital_id, seg["filter_rules"])}), 200


@segment_bp.route("/<int:segment_id>", methods=["PUT"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def edit_segment(segment_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    seg = update_segment(g.hospital_id, segment_id, data)
    return jsonify({"message": "Segment updated.", "segment": seg}), 200


@segment_bp.route("/<int:segment_id>", methods=["DELETE"])
@require_hospital_access(roles=["admin"])
def remove_segment(segment_id):
    delete_segment(g.hospital_id, segment_id)
    return jsonify({"message": "Segment deleted."}), 200
