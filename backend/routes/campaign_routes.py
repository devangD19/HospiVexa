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
    evaluate_audience_eligibility,
    get_campaign_by_id,
    list_campaigns,
    pause_campaign,
    preview_campaign,
    resume_campaign,
    retry_campaign_failed,
    set_campaign_archived,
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
    include_archived = str(request.args.get("include_archived", "")).lower() in {"1", "true", "yes"}
    result = list_campaigns(
        hospital_id=g.hospital_id,
        status=request.args.get("status"),
        category=request.args.get("category"),
        date_from=request.args.get("date_from"),
        date_to=request.args.get("date_to"),
        include_archived=include_archived,
        search=request.args.get("search"),
        page=page,
        limit=limit,
        offset=offset,
    )
    return jsonify(result), 200


@campaign_bp.route("/preview-audience", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def preview_campaign_audience():
    """Return total selected, eligible, and excluded recipient counts with reasons before launch."""
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    summary = evaluate_audience_eligibility(
        hospital_id=g.hospital_id,
        patient_ids=data.get("patient_ids"),
        segment_id=int(data["segment_id"]) if data.get("segment_id") else None,
        target_department=(data.get("target_department") or "").strip() or None,
        target_tag=(data.get("target_tag") or "").strip() or None,
    )
    return jsonify(summary), 200


@campaign_bp.route("", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def add_campaign():
    data = request.get_json(silent=True)
    validate_required_fields(data, ["name", "template_id"])
    # Never trust frontend hospital_id
    sanitized = {k: v for k, v in data.items() if k != "hospital_id"}
    campaign = create_campaign(g.hospital_id, sanitized, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "campaign.created",
        resource_type="campaign",
        resource_id=campaign["id"],
        details={
            "hospital_id": g.hospital_id,
            "name": campaign["name"],
            "category": campaign.get("category"),
            "total_recipients": campaign["total_recipients"],
        },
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
    sanitized = {k: v for k, v in data.items() if k != "hospital_id"}
    campaign = update_campaign(g.hospital_id, campaign_id, sanitized, admin_id=g.current_admin["id"])
    return jsonify({"message": "Draft campaign updated.", "campaign": campaign}), 200


@campaign_bp.route("/<int:campaign_id>/duplicate", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def clone_campaign(campaign_id):
    campaign = duplicate_campaign(g.hospital_id, campaign_id, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "campaign.duplicated",
        resource_type="campaign",
        resource_id=campaign["id"],
        details={"hospital_id": g.hospital_id, "source_campaign_id": campaign_id},
    )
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


@campaign_bp.route("/<int:campaign_id>/pause", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def pause_existing_campaign(campaign_id):
    campaign = pause_campaign(g.hospital_id, campaign_id, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "campaign.paused",
        resource_type="campaign",
        resource_id=campaign_id,
        details={"hospital_id": g.hospital_id},
    )
    return jsonify({"message": "Campaign paused.", "campaign": campaign}), 200


@campaign_bp.route("/<int:campaign_id>/resume", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def resume_existing_campaign(campaign_id):
    campaign = resume_campaign(g.hospital_id, campaign_id, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "campaign.resumed",
        resource_type="campaign",
        resource_id=campaign_id,
        details={"hospital_id": g.hospital_id, "status": campaign["status"]},
    )
    return jsonify({"message": f"Campaign resumed ({campaign['status']}).", "campaign": campaign}), 200


@campaign_bp.route("/<int:campaign_id>/cancel", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def cancel_existing_campaign(campaign_id):
    campaign = cancel_campaign(g.hospital_id, campaign_id, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "campaign.cancelled",
        resource_type="campaign",
        resource_id=campaign_id,
        details={"hospital_id": g.hospital_id},
    )
    return jsonify({"message": "Campaign cancelled.", "campaign": campaign}), 200


@campaign_bp.route("/<int:campaign_id>/retry-failed", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def retry_failed(campaign_id):
    body = request.get_json(silent=True) or {}
    recipient_ids = body.get("recipient_ids") if isinstance(body, dict) else None
    result = retry_campaign_failed(
        g.hospital_id,
        campaign_id,
        admin_id=g.current_admin["id"],
        recipient_ids=recipient_ids,
    )
    log_admin_action(
        g.current_admin["id"],
        "campaign.retry_failed",
        resource_type="campaign",
        resource_id=campaign_id,
        details={
            "hospital_id": g.hospital_id,
            "retried_count": result["retried_count"],
            "skipped_unsubscribed_count": result["skipped_unsubscribed_count"],
            "skipped_permanent_count": result["skipped_permanent_count"],
        },
    )
    return jsonify({
        "message": f"Re-queued {result['retried_count']} eligible failed message(s).",
        **result,
    }), 200


@campaign_bp.route("/<int:campaign_id>/archive", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def archive_existing_campaign(campaign_id):
    campaign = set_campaign_archived(g.hospital_id, campaign_id, archived=True, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "campaign.archived",
        resource_type="campaign",
        resource_id=campaign_id,
        details={"hospital_id": g.hospital_id},
    )
    return jsonify({"message": "Campaign archived.", "campaign": campaign}), 200


@campaign_bp.route("/<int:campaign_id>/restore", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def restore_existing_campaign(campaign_id):
    campaign = set_campaign_archived(g.hospital_id, campaign_id, archived=False, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "campaign.restored",
        resource_type="campaign",
        resource_id=campaign_id,
        details={"hospital_id": g.hospital_id},
    )
    return jsonify({"message": "Campaign restored.", "campaign": campaign}), 200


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
