from flask import Blueprint, Response, jsonify, request

from config.settings import Config
from services.auth_service import require_hospital_access
from services.errors import APIError
from services.validation import parse_positive_int
from services.webhook_service import list_message_logs, process_whatsapp_webhook_payload
from services.whatsapp_service import verify_webhook_signature

webhook_bp = Blueprint("webhooks", __name__, url_prefix="/api/webhooks")


@webhook_bp.route("/whatsapp", methods=["GET"])
def verify_whatsapp_webhook():
    """Handle Meta WhatsApp webhook verification challenge."""
    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")

    if not Config.WHATSAPP_WEBHOOK_VERIFY_TOKEN:
        return Response("Webhook verify token not configured", status=403)

    if mode == "subscribe" and token == Config.WHATSAPP_WEBHOOK_VERIFY_TOKEN and challenge is not None:
        return Response(challenge, status=200, mimetype="text/plain")

    return Response("Forbidden", status=403)


@webhook_bp.route("/whatsapp", methods=["POST"])
def receive_whatsapp_webhook():
    """Receive delivery status updates and inbound patient replies from Meta (fail-closed)."""
    raw_body = request.get_data()
    signature = request.headers.get("X-Hub-Signature-256")
    if not verify_webhook_signature(raw_body, signature):
        raise APIError("Invalid or missing webhook signature.", 403)

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise APIError("Webhook payload must be valid JSON.", 400)

    summary = process_whatsapp_webhook_payload(payload)
    return jsonify({"status": "ok", **summary}), 200


@webhook_bp.route("/logs", methods=["GET"])
@require_hospital_access()
def get_webhook_and_message_logs():
    """List recent outbound, webhook status, and inbound logs strictly scoped to the hospital."""
    campaign_id = parse_positive_int(request.args.get("campaign_id"), "campaign_id")
    direction = request.args.get("direction")
    if direction:
        allowed = {"outbound", "inbound", "webhook_status"}
        if direction.strip() not in allowed:
            raise APIError(
                f"Invalid direction '{direction}'. Allowed: {', '.join(sorted(allowed))}.",
                400,
            )
    limit = parse_positive_int(request.args.get("limit"), "limit", default=50, max_value=200)
    logs = list_message_logs(
        hospital_id=g.hospital_id,
        campaign_id=campaign_id,
        direction=direction,
        limit=limit,
    )
    return jsonify({"logs": logs}), 200
