from flask import Blueprint, current_app, g, jsonify, request

from services.audit_service import log_admin_action
from services.auth_service import require_auth
from services.campaign_service import (
    cancel_campaign,
    create_campaign,
    delete_campaign,
    dispatch_campaign,
    dispatch_campaign_in_background,
    get_campaign_by_id,
    list_campaigns,
)
from services.scheduler_service import run_due_scheduled_campaigns
from services.validation import parse_pagination, validate_required_fields

campaign_bp = Blueprint("campaigns", __name__, url_prefix="/api/campaigns")


@campaign_bp.route("", methods=["GET"])
@require_auth()
def get_campaigns():
    """List campaigns with optional status/search filter and pagination."""
    page, limit, offset = parse_pagination(request.args)
    result = list_campaigns(
        status=request.args.get("status"),
        search=request.args.get("search"),
        page=page,
        limit=limit,
        offset=offset,
    )
    return jsonify(result), 200


@campaign_bp.route("", methods=["POST"])
@require_auth(roles=["super_admin", "admin", "campaign_manager"])
def add_campaign():
    """Create a new WhatsApp campaign (draft or scheduled)."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["name", "template_id"])
    campaign = create_campaign(data, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "campaign.created",
        resource_type="campaign",
        resource_id=campaign["id"],
        details={"name": campaign["name"], "status": campaign["status"], "total_recipients": campaign["total_recipients"]},
    )
    return jsonify({"message": "Campaign created successfully.", "campaign": campaign}), 201


@campaign_bp.route("/<int:campaign_id>", methods=["GET"])
@require_auth()
def get_campaign(campaign_id):
    """Fetch a single campaign including its recipients and delivery statuses."""
    campaign = get_campaign_by_id(campaign_id)
    return jsonify({"campaign": campaign}), 200


@campaign_bp.route("/<int:campaign_id>/send", methods=["POST"])
@require_auth(roles=["super_admin", "admin", "campaign_manager"])
def send_campaign(campaign_id):
    """Dispatch pending recipients of a campaign via WhatsApp Cloud API.

    Supports optional asynchronous mode via ?async=true or JSON {"async": true}.
    """
    body = request.get_json(silent=True) or {}
    run_async = (
        request.args.get("async", "").lower() == "true"
        or bool(isinstance(body, dict) and body.get("async"))
    )

    if run_async:
        campaign = dispatch_campaign_in_background(current_app._get_current_object(), campaign_id)
        log_admin_action(
            g.current_admin["id"],
            "campaign.dispatch_queued",
            resource_type="campaign",
            resource_id=campaign_id,
        )
        return jsonify({
            "message": "Campaign dispatch started in background.",
            "campaign": campaign,
        }), 202

    campaign = dispatch_campaign(campaign_id)
    log_admin_action(
        g.current_admin["id"],
        "campaign.dispatched",
        resource_type="campaign",
        resource_id=campaign_id,
        details={"status": campaign["status"], "sent": campaign["sent_count"], "failed": campaign["failed_count"]},
    )
    return jsonify({"message": "Campaign dispatch finished.", "campaign": campaign}), 200


@campaign_bp.route("/<int:campaign_id>/cancel", methods=["POST"])
@require_auth(roles=["super_admin", "admin", "campaign_manager"])
def cancel_existing_campaign(campaign_id):
    """Cancel a draft, scheduled, or paused campaign."""
    campaign = cancel_campaign(campaign_id)
    log_admin_action(
        g.current_admin["id"],
        "campaign.cancelled",
        resource_type="campaign",
        resource_id=campaign_id,
    )
    return jsonify({"message": "Campaign cancelled.", "campaign": campaign}), 200


@campaign_bp.route("/run-scheduled", methods=["POST"])
@require_auth(roles=["super_admin", "admin", "campaign_manager"])
def trigger_scheduled_campaigns():
    """Dispatch all scheduled campaigns whose UTC scheduled_at timestamp has passed."""
    result = run_due_scheduled_campaigns()
    log_admin_action(
        g.current_admin["id"],
        "campaign.run_scheduled",
        resource_type="campaign",
        details=result,
    )
    return jsonify({
        "message": f"Processed {result['processed_count']} due scheduled campaign(s).",
        **result,
    }), 200


@campaign_bp.route("/<int:campaign_id>", methods=["DELETE"])
@require_auth(roles=["super_admin", "admin"])
def remove_campaign(campaign_id):
    """Delete a draft or cancelled campaign."""
    delete_campaign(campaign_id)
    log_admin_action(
        g.current_admin["id"],
        "campaign.deleted",
        resource_type="campaign",
        resource_id=campaign_id,
    )
    return jsonify({"message": "Campaign deleted."}), 200
