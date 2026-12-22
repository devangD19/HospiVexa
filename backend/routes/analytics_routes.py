from flask import Blueprint, Response, g, jsonify, request

from services.analytics_service import (
    export_campaign_report_csv,
    get_analytics_overview,
    get_campaign_analytics,
)
from services.auth_service import require_hospital_access

analytics_bp = Blueprint("analytics", __name__, url_prefix="/api/analytics")


@analytics_bp.route("/overview", methods=["GET"])
@require_hospital_access()
def analytics_overview():
    """Return hospital-scoped campaign, subscription, trend, and department analytics."""
    return jsonify(
        get_analytics_overview(
            g.hospital_id,
            date_from=request.args.get("date_from"),
            date_to=request.args.get("date_to"),
            days=request.args.get("days"),
        )
    ), 200


@analytics_bp.route("/campaigns/<int:campaign_id>", methods=["GET"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def campaign_analytics(campaign_id):
    """Return delivery breakdown for a specific campaign in the caller's hospital."""
    return jsonify(get_campaign_analytics(g.hospital_id, campaign_id)), 200


@analytics_bp.route("/campaigns/<int:campaign_id>/export", methods=["GET"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def export_campaign_csv(campaign_id):
    """Download a formula-safe CSV delivery report for a campaign in the caller's hospital."""
    csv_text = export_campaign_report_csv(g.hospital_id, campaign_id)
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=campaign_{campaign_id}_report.csv"
        },
    )
