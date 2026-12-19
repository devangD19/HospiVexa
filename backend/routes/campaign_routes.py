from flask import Blueprint, g, jsonify, request

from services.auth_service import require_auth
from services.campaign_service import (
    cancel_campaign,
    create_campaign,
    delete_campaign,
    dispatch_campaign,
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
@require_auth()
def add_campaign():
    """Create a new WhatsApp campaign (draft or scheduled)."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["name", "template_id"])
    campaign = create_campaign(data, admin_id=g.current_admin["id"])
    return jsonify({"message": "Campaign created successfully.", "campaign": campaign}), 201


@campaign_bp.route("/<int:campaign_id>", methods=["GET"])
@require_auth()
def get_campaign(campaign_id):
    """Fetch a single campaign including its recipients and delivery statuses."""
    campaign = get_campaign_by_id(campaign_id)
    return jsonify({"campaign": campaign}), 200


@campaign_bp.route("/<int:campaign_id>/send", methods=["POST"])
@require_auth()
def send_campaign(campaign_id):
    """Dispatch pending recipients of a campaign via WhatsApp Cloud API."""
    campaign = dispatch_campaign(campaign_id)
    return jsonify({"message": "Campaign dispatch finished.", "campaign": campaign}), 200


@campaign_bp.route("/<int:campaign_id>/cancel", methods=["POST"])
@require_auth()
def cancel_existing_campaign(campaign_id):
    """Cancel a draft or scheduled campaign."""
    campaign = cancel_campaign(campaign_id)
    return jsonify({"message": "Campaign cancelled.", "campaign": campaign}), 200


@campaign_bp.route("/run-scheduled", methods=["POST"])
@require_auth()
def trigger_scheduled_campaigns():
    """Dispatch all scheduled campaigns whose scheduled_at timestamp has passed."""
    result = run_due_scheduled_campaigns()
    return jsonify({
        "message": f"Processed {result['processed_count']} due scheduled campaign(s).",
        **result,
    }), 200


@campaign_bp.route("/<int:campaign_id>", methods=["DELETE"])
@require_auth(roles=["super_admin", "admin"])
def remove_campaign(campaign_id):
    """Delete a draft or cancelled campaign."""
    delete_campaign(campaign_id)
    return jsonify({"message": "Campaign deleted."}), 200
