from flask import Blueprint, g, jsonify, request

from services.audit_service import log_admin_action
from services.auth_service import require_hospital_access
from services.errors import APIError
from services.template_service import (
    USE_CASE_CATEGORIES,
    create_template,
    delete_template,
    duplicate_template,
    get_template_by_id,
    list_templates,
    render_template_text,
    set_template_archived,
    update_template,
)
from services.validation import validate_required_fields
from services.whatsapp_service import submit_template_to_meta

template_bp = Blueprint("templates", __name__, url_prefix="/api/templates")


@template_bp.route("/categories", methods=["GET"])
@require_hospital_access()
def get_template_categories():
    return jsonify({"categories": USE_CASE_CATEGORIES}), 200


@template_bp.route("", methods=["GET"])
@require_hospital_access()
def get_templates():
    """List WhatsApp templates strictly scoped to the caller's hospital."""
    templates = list_templates(
        hospital_id=g.hospital_id,
        search=request.args.get("search"),
        category=request.args.get("category"),
        use_case_category=request.args.get("use_case_category"),
        approval_status=request.args.get("approval_status"),
        include_archived=request.args.get("include_archived", "").lower() == "true",
    )
    return jsonify({"templates": templates, "categories": USE_CASE_CATEGORIES}), 200


@template_bp.route("", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def add_template():
    """Create a new hospital-owned WhatsApp message template (defaults to DRAFT)."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["name", "body_text"])
    template = create_template(
        g.hospital_id,
        data,
        admin_id=g.current_admin["id"],
        actor_role=g.current_admin["role"],
    )
    log_admin_action(
        g.current_admin["id"],
        "template.created",
        resource_type="template",
        resource_id=template["id"],
        hospital_id=g.hospital_id,
        details={"hospital_id": g.hospital_id, "name": template["name"], "status": template["approval_status"]},
    )
    return jsonify({"message": "Template created as Local Draft.", "template": template}), 201


@template_bp.route("/<int:template_id>", methods=["GET"])
@require_hospital_access()
def get_template(template_id):
    template = get_template_by_id(g.hospital_id, template_id)
    return jsonify({"template": template}), 200


@template_bp.route("/<int:template_id>", methods=["PUT"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def edit_template(template_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    template = update_template(g.hospital_id, template_id, data, actor_role=g.current_admin["role"])
    log_admin_action(
        g.current_admin["id"],
        "template.updated",
        resource_type="template",
        resource_id=template_id,
        hospital_id=g.hospital_id,
        details={"hospital_id": g.hospital_id, "status": template["approval_status"]},
    )
    return jsonify({"message": "Template updated.", "template": template}), 200


@template_bp.route("/<int:template_id>/duplicate", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def clone_template(template_id):
    template = duplicate_template(g.hospital_id, template_id, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "template.duplicated",
        resource_type="template",
        resource_id=template["id"],
        hospital_id=g.hospital_id,
        details={"source_id": template_id, "name": template["name"]},
    )
    return jsonify({"message": "Template duplicated as Local Draft.", "template": template}), 201


@template_bp.route("/<int:template_id>/archive", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def archive_existing_template(template_id):
    template = set_template_archived(g.hospital_id, template_id, True)
    log_admin_action(
        g.current_admin["id"],
        "template.archived",
        resource_type="template",
        resource_id=template_id,
        hospital_id=g.hospital_id,
    )
    return jsonify({"message": "Template archived.", "template": template}), 200


@template_bp.route("/<int:template_id>/restore", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def restore_existing_template(template_id):
    template = set_template_archived(g.hospital_id, template_id, False)
    log_admin_action(
        g.current_admin["id"],
        "template.restored",
        resource_type="template",
        resource_id=template_id,
        hospital_id=g.hospital_id,
    )
    return jsonify({"message": "Template restored.", "template": template}), 200


@template_bp.route("/<int:template_id>/submit-to-meta", methods=["POST"])
@require_hospital_access(roles=["admin"])
def submit_to_meta(template_id):
    """Submit a local hospital template to Meta Graph API (never fakes approval)."""
    template = submit_template_to_meta(g.hospital_id, template_id)
    log_admin_action(
        g.current_admin["id"],
        "template.submitted_to_meta",
        resource_type="template",
        resource_id=template_id,
        hospital_id=g.hospital_id,
        details={"meta_template_id": template.get("meta_template_id"), "status": template["approval_status"]},
    )
    return jsonify({
        "message": "Template submitted to Meta for approval.",
        "template": template,
    }), 200


@template_bp.route("/<int:template_id>", methods=["DELETE"])
@require_hospital_access(roles=["admin"])
def remove_template(template_id):
    delete_template(g.hospital_id, template_id)
    log_admin_action(
        g.current_admin["id"],
        "template.deleted",
        resource_type="template",
        resource_id=template_id,
        hospital_id=g.hospital_id,
    )
    return jsonify({"message": "Template deleted."}), 200


@template_bp.route("/<int:template_id>/preview", methods=["POST"])
@require_hospital_access()
def preview_template(template_id):
    template = get_template_by_id(g.hospital_id, template_id)
    data = request.get_json(silent=True) or {}
    variables = data.get("variables", {})
    header_variables = data.get("header_variables", variables)
    return jsonify({
        "template_id": template["id"],
        "name": template["name"],
        "rendered": {
            "header": render_template_text(template["header_text"], header_variables),
            "body": render_template_text(template["body_text"], variables),
            "footer": template["footer_text"] or "",
            "buttons": template.get("buttons") or [],
        },
    }), 200
