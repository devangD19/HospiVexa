from flask import Blueprint, current_app, g, jsonify, request

from services.audit_service import log_admin_action
from services.auth_service import require_hospital_access
from services.campaign_service import (
    approve_campaign,
    cancel_campaign,
    create_campaign,
    delete_campaign,
    dispatch_campaign,
    dispatch_campaign_in_background,
    duplicate_campaign,
    get_campaign_by_id,
    list_campaigns,
    preview_campaign,
    update_campaign,
)
from services.errors import APIError
from services.scheduler_service import run_due_scheduled_campaigns
from services.validation import parse_pagination, validate_required_fields

campaign_bp = Blueprint("campaigns", __name__, url_prefix="/api/campaigns")


@campaign_bp.route("", methods=["GET"])
@require_hospital_access()
def get_campaigns():
    page, limit, offset = parse_pagination(request.args)
    result = list_campaigns(
        hospital_id=g.hospital_id,
        status=request.args.get("status"),
        search=request.args.get("search"),
        page=page,
        limit=limit,
        offset=offset,
    )
    return jsonify(result), 200


@campaign_bp.route("", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def add_campaign():
    data = request.get_json(silent=True)
    validate_required_fields(data, ["name", "template_id"])
    campaign = create_campaign(g.hospital_id, data, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "campaign.created",
        resource_type="campaign",
        resource_id=campaign["id"],
        details={"hospital_id": g.hospital_id, "name": campaign["name"], "total_recipients": campaign["total_recipients"]},
    )
    return jsonify({"message": "Draft campaign created. Approve before sending.", "campaign": campaign}), 201


@campaign_bp.route("/<int:campaign_id>", methods=["GET"])
@require_hospital_access()
def get_campaign(campaign_id):
    return jsonify({"campaign": get_campaign_by_id(g.hospital_id, campaign_id)}), 200


@campaign_bp.route("/<int:campaign_id>", methods=["PUT"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def edit_campaign(campaign_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    campaign = update_campaign(g.hospital_id, campaign_id, data)
    return jsonify({"message": "Draft campaign updated.", "campaign": campaign}), 200


@campaign_bp.route("/<int:campaign_id>/duplicate", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def clone_campaign(campaign_id):
    campaign = duplicate_campaign(g.hospital_id, campaign_id, admin_id=g.current_admin["id"])
    return jsonify({"message": "Campaign duplicated as draft.", "campaign": campaign}), 201


@campaign_bp.route("/<int:campaign_id>/preview", methods=["GET"])
@require_hospital_access()
def get_campaign_preview(campaign_id):
    return jsonify(preview_campaign(g.hospital_id, campaign_id)), 200


@campaign_bp.route("/<int:campaign_id>/approve", methods=["POST"])
@require_hospital_access(roles=["admin"])
def approve_existing_campaign(campaign_id):
    campaign = approve_campaign(g.hospital_id, campaign_id, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "campaign.approved",
        resource_type="campaign",
        resource_id=campaign_id,
        details={"hospital_id": g.hospital_id, "status": campaign["status"]},
    )
    return jsonify({"message": f"Campaign approved ({campaign['status']}).", "campaign": campaign}), 200


@campaign_bp.route("/<int:campaign_id>/send", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def send_campaign(campaign_id):
    body = request.get_json(silent=True) or {}
    run_async = (
        request.args.get("async", "").lower() == "true"
        or bool(isinstance(body, dict) and body.get("async"))
    )

    if run_async:
        campaign = dispatch_campaign_in_background(
            current_app._get_current_object(), g.hospital_id, campaign_id
        )
        log_admin_action(
            g.current_admin["id"],
            "campaign.dispatch_queued",
            resource_type="campaign",
            resource_id=campaign_id,
            details={"hospital_id": g.hospital_id},
        )
        return jsonify({"message": "Campaign dispatch started in background.", "campaign": campaign}), 202

    campaign = dispatch_campaign(g.hospital_id, campaign_id)
    log_admin_action(
        g.current_admin["id"],
        "campaign.dispatched",
        resource_type="campaign",
        resource_id=campaign_id,
        details={
            "hospital_id": g.hospital_id,
            "status": campaign["status"],
            "sent": campaign["sent_count"],
            "failed": campaign["failed_count"],
        },
    )
    return jsonify({"message": "Campaign dispatch processed.", "campaign": campaign}), 200


@campaign_bp.route("/<int:campaign_id>/cancel", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def cancel_existing_campaign(campaign_id):
    campaign = cancel_campaign(g.hospital_id, campaign_id)
    log_admin_action(
        g.current_admin["id"],
        "campaign.cancelled",
        resource_type="campaign",
        resource_id=campaign_id,
        details={"hospital_id": g.hospital_id},
    )
    return jsonify({"message": "Campaign cancelled.", "campaign": campaign}), 200


@campaign_bp.route("/run-scheduled", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def trigger_scheduled_campaigns():
    result = run_due_scheduled_campaigns(hospital_id=g.hospital_id)
    log_admin_action(
        g.current_admin["id"],
        "campaign.run_scheduled",
        resource_type="campaign",
        details={"hospital_id": g.hospital_id, **result},
    )
    return jsonify({
        "message": f"Processed {result['processed_count']} due scheduled campaign(s).",
        **result,
    }), 200


@campaign_bp.route("/<int:campaign_id>", methods=["DELETE"])
@require_hospital_access(roles=["admin"])
def remove_campaign(campaign_id):
    delete_campaign(g.hospital_id, campaign_id)
    log_admin_action(
        g.current_admin["id"],
        "campaign.deleted",
        resource_type="campaign",
        resource_id=campaign_id,
        details={"hospital_id": g.hospital_id},
    )
    return jsonify({"message": "Campaign deleted."}), 200
