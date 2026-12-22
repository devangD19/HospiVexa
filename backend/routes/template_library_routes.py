from flask import Blueprint, g, jsonify, request

from services.audit_service import log_admin_action
from services.auth_service import require_hospital_access, require_platform_admin
from services.errors import APIError
from services.template_library_service import (
    copy_platform_template_to_hospital,
    create_platform_template,
    get_platform_template_by_id,
    list_platform_templates,
    set_platform_template_archived,
    set_platform_template_published,
    update_platform_template,
)
from services.template_service import USE_CASE_CATEGORIES
from services.validation import validate_required_fields

template_library_bp = Blueprint("template_library", __name__)


# ------------------------------------------------------------------
# Platform Admin management routes (/api/platform/template-library)
# ------------------------------------------------------------------
@template_library_bp.route("/api/platform/template-library", methods=["GET"])
@require_platform_admin()
def platform_list_templates():
    published_param = request.args.get("published")
    published_only = published_param.lower() == "true" if published_param else False
    include_archived = request.args.get("include_archived", "").lower() == "true"
    items = list_platform_templates(
        search=request.args.get("search"),
        use_case_category=request.args.get("use_case_category"),
        meta_category=request.args.get("meta_category"),
        published_only=published_only,
        include_archived=include_archived,
    )
    return jsonify({"templates": items, "categories": USE_CASE_CATEGORIES}), 200


@template_library_bp.route("/api/platform/template-library", methods=["POST"])
@require_platform_admin()
def platform_create_template():
    data = request.get_json(silent=True)
    validate_required_fields(data, ["name", "body_text"])
    tpl = create_platform_template(data, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "platform_template.created",
        resource_type="platform_template",
        resource_id=tpl["id"],
        hospital_id=None,
        details={"name": tpl["name"], "is_published": tpl["is_published"]},
    )
    return jsonify({"message": "Platform template created.", "template": tpl}), 201


@template_library_bp.route("/api/platform/template-library/<int:template_id>", methods=["PUT"])
@require_platform_admin()
def platform_edit_template(template_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    tpl = update_platform_template(template_id, data)
    log_admin_action(
        g.current_admin["id"],
        "platform_template.updated",
        resource_type="platform_template",
        resource_id=template_id,
        hospital_id=None,
        details={"name": tpl["name"]},
    )
    return jsonify({"message": "Platform template updated.", "template": tpl}), 200


@template_library_bp.route("/api/platform/template-library/<int:template_id>/publish", methods=["PATCH"])
@require_platform_admin()
def platform_publish_template(template_id):
    data = request.get_json(silent=True) or {}
    published = bool(data.get("is_published", True))
    tpl = set_platform_template_published(template_id, published)
    log_admin_action(
        g.current_admin["id"],
        "platform_template.published" if published else "platform_template.unpublished",
        resource_type="platform_template",
        resource_id=template_id,
        hospital_id=None,
    )
    return jsonify({
        "message": "Template published to hospitals." if published else "Template unpublished.",
        "template": tpl,
    }), 200


@template_library_bp.route("/api/platform/template-library/<int:template_id>/archive", methods=["POST"])
@require_platform_admin()
def platform_archive_template(template_id):
    tpl = set_platform_template_archived(template_id, True)
    log_admin_action(
        g.current_admin["id"],
        "platform_template.archived",
        resource_type="platform_template",
        resource_id=template_id,
        hospital_id=None,
    )
    return jsonify({"message": "Platform template archived.", "template": tpl}), 200


@template_library_bp.route("/api/platform/template-library/<int:template_id>/restore", methods=["POST"])
@require_platform_admin()
def platform_restore_template(template_id):
    tpl = set_platform_template_archived(template_id, False)
    log_admin_action(
        g.current_admin["id"],
        "platform_template.restored",
        resource_type="platform_template",
        resource_id=template_id,
        hospital_id=None,
    )
    return jsonify({"message": "Platform template restored.", "template": tpl}), 200


# ------------------------------------------------------------------
# Hospital browse & independent copy routes (/api/template-library)
# ------------------------------------------------------------------
@template_library_bp.route("/api/template-library", methods=["GET"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def hospital_browse_library():
    items = list_platform_templates(
        search=request.args.get("search"),
        use_case_category=request.args.get("use_case_category"),
        meta_category=request.args.get("meta_category"),
        published_only=True,
        include_archived=False,
    )
    return jsonify({"templates": items, "categories": USE_CASE_CATEGORIES}), 200


@template_library_bp.route("/api/template-library/<int:template_id>", methods=["GET"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def hospital_view_library_template(template_id):
    return jsonify({"template": get_platform_template_by_id(template_id, published_only=True)}), 200


@template_library_bp.route("/api/template-library/<int:template_id>/copy", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def hospital_copy_library_template(template_id):
    data = request.get_json(silent=True) or {}
    custom_name = (data.get("name") or "").strip() or None
    copied = copy_platform_template_to_hospital(
        hospital_id=g.hospital_id,
        platform_template_id=template_id,
        admin_id=g.current_admin["id"],
        custom_name=custom_name,
    )
    log_admin_action(
        g.current_admin["id"],
        "template.copied_from_library",
        resource_type="template",
        resource_id=copied["id"],
        hospital_id=g.hospital_id,
        details={"source_platform_template_id": template_id, "name": copied["name"]},
    )
    return jsonify({
        "message": "Template copied to your hospital workspace as a Local Draft.",
        "template": copied,
    }), 201
