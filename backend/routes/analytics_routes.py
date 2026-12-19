from flask import Blueprint, Response, jsonify

from services.analytics_service import (
    export_campaign_report_csv,
    get_analytics_overview,
    get_campaign_analytics,
)
from services.auth_service import require_auth

analytics_bp = Blueprint("analytics", __name__, url_prefix="/api/analytics")


@analytics_bp.route("/overview", methods=["GET"])
@require_auth()
def analytics_overview():
    """Return global campaign, consent, and department analytics."""
    return jsonify(get_analytics_overview()), 200


@analytics_bp.route("/campaigns/<int:campaign_id>", methods=["GET"])
@require_auth()
def campaign_analytics(campaign_id):
    """Return delivery breakdown for a specific campaign."""
    return jsonify(get_campaign_analytics(campaign_id)), 200


@analytics_bp.route("/campaigns/<int:campaign_id>/export", methods=["GET"])
@require_auth()
def export_campaign_csv(campaign_id):
    """Download a CSV delivery report for a specific campaign."""
    csv_text = export_campaign_report_csv(campaign_id)
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=campaign_{campaign_id}_report.csv"
        },
    )
