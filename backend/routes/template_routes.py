from flask import Blueprint, g, jsonify, request

from services.audit_service import log_admin_action
from services.auth_service import require_auth
from services.errors import APIError
from services.template_service import (
    create_template,
    delete_template,
    get_template_by_id,
    list_templates,
    render_template_text,
    update_template,
)
from services.validation import validate_required_fields

template_bp = Blueprint("templates", __name__, url_prefix="/api/templates")


@template_bp.route("", methods=["GET"])
@require_auth()
def get_templates():
    """List WhatsApp templates with optional search, category, and approval status filters."""
    templates = list_templates(
        search=request.args.get("search"),
        category=request.args.get("category"),
        approval_status=request.args.get("approval_status"),
    )
    return jsonify({"templates": templates}), 200


@template_bp.route("", methods=["POST"])
@require_auth(roles=["super_admin", "admin", "campaign_manager"])
def add_template():
    """Create a new WhatsApp message template."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["name", "body_text"])
    template = create_template(
        data,
        admin_id=g.current_admin["id"],
        actor_role=g.current_admin["role"],
    )
    log_admin_action(
        g.current_admin["id"],
        "template.created",
        resource_type="template",
        resource_id=template["id"],
        details={"name": template["name"], "status": template["approval_status"]},
    )
    return jsonify({"message": "WhatsApp template created.", "template": template}), 201


@template_bp.route("/<int:template_id>", methods=["GET"])
@require_auth()
def get_template(template_id):
    """Get a single WhatsApp template by ID."""
    template = get_template_by_id(template_id)
    return jsonify({"template": template}), 200


@template_bp.route("/<int:template_id>", methods=["PUT"])
@require_auth(roles=["super_admin", "admin", "campaign_manager"])
def edit_template(template_id):
    """Update a WhatsApp template."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    template = update_template(template_id, data, actor_role=g.current_admin["role"])
    log_admin_action(
        g.current_admin["id"],
        "template.updated",
        resource_type="template",
        resource_id=template_id,
        details={"status": template["approval_status"]},
    )
    return jsonify({"message": "WhatsApp template updated.", "template": template}), 200


@template_bp.route("/<int:template_id>", methods=["DELETE"])
@require_auth(roles=["super_admin", "admin"])
def remove_template(template_id):
    """Delete a WhatsApp template."""
    delete_template(template_id)
    log_admin_action(
        g.current_admin["id"],
        "template.deleted",
        resource_type="template",
        resource_id=template_id,
    )
    return jsonify({"message": "WhatsApp template deleted."}), 200


@template_bp.route("/<int:template_id>/preview", methods=["POST"])
@require_auth()
def preview_template(template_id):
    """Preview a template rendered with sample placeholder values."""
    template = get_template_by_id(template_id)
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
        },
    }), 200
