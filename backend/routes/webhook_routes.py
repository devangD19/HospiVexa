import hmac
from flask import Blueprint, Response, g, jsonify, request

from config.settings import Config
from services.auth_service import require_hospital_access
from services.errors import APIError
from services.validation import parse_positive_int
from services.webhook_service import list_message_logs, process_whatsapp_webhook_payload
from services.whatsapp_service import (
    get_decrypted_hospital_credentials,
    resolve_hospital_id_by_phone_number_id,
    verify_webhook_signature,
)

webhook_bp = Blueprint("webhooks", __name__, url_prefix="/api/webhooks")


def _extract_phone_number_id(payload):
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            meta = (change.get("value") or {}).get("metadata") or {}
            pnid = meta.get("phone_number_id")
            if pnid:
                return str(pnid).strip()
    return None


@webhook_bp.route("/whatsapp", methods=["GET"])
def verify_whatsapp_webhook():
    """Handle Meta WhatsApp webhook verification challenge (global fallback)."""
    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")

    if not Config.WHATSAPP_WEBHOOK_VERIFY_TOKEN:
        return Response("Webhook verify token not configured", status=403)

    if mode == "subscribe" and token and hmac.compare_digest(token, Config.WHATSAPP_WEBHOOK_VERIFY_TOKEN) and challenge is not None:
        return Response(challenge, status=200, mimetype="text/plain")

    return Response("Forbidden", status=403)


@webhook_bp.route("/whatsapp/<int:hospital_id>", methods=["GET"])
def verify_hospital_whatsapp_webhook(hospital_id):
    """Handle hospital-specific Meta WhatsApp webhook verification challenge."""
    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")

    creds = get_decrypted_hospital_credentials(hospital_id)
    expected = creds["webhook_verify_token"]
    if not expected:
        return Response("Webhook verify token not configured", status=403)

    if mode == "subscribe" and token and hmac.compare_digest(token, expected) and challenge is not None:
        return Response(challenge, status=200, mimetype="text/plain")

    return Response("Forbidden", status=403)


@webhook_bp.route("/whatsapp", methods=["POST"])
def receive_whatsapp_webhook():
    """Receive Meta webhooks and route strictly to the owning hospital via verified phone_number_id."""
    raw_body = request.get_data()
    signature = request.headers.get("X-Hub-Signature-256")
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise APIError("Webhook payload must be valid JSON.", 400)

    pnid = _extract_phone_number_id(payload)
    scoped_hospital_id = resolve_hospital_id_by_phone_number_id(pnid) if pnid else None
    app_secret = None
    if scoped_hospital_id is not None:
        creds = get_decrypted_hospital_credentials(scoped_hospital_id)
        app_secret = creds["app_secret"]

    if not verify_webhook_signature(raw_body, signature, app_secret=app_secret):
        raise APIError("Invalid or missing webhook signature.", 403)

    summary = process_whatsapp_webhook_payload(payload, scoped_hospital_id=scoped_hospital_id)
    return jsonify({"status": "ok", "routed_hospital_id": scoped_hospital_id, **summary}), 200


@webhook_bp.route("/whatsapp/<int:hospital_id>", methods=["POST"])
def receive_hospital_whatsapp_webhook(hospital_id):
    """Receive Meta webhooks pinned to a specific hospital using that hospital's app secret."""
    raw_body = request.get_data()
    signature = request.headers.get("X-Hub-Signature-256")
    creds = get_decrypted_hospital_credentials(hospital_id)
    if not verify_webhook_signature(raw_body, signature, app_secret=creds["app_secret"]):
        raise APIError("Invalid or missing webhook signature.", 403)

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise APIError("Webhook payload must be valid JSON.", 400)

    # Reject cross-hospital payload spoofing if metadata.phone_number_id does not match this hospital
    pnid = _extract_phone_number_id(payload)
    if pnid:
        resolved = resolve_hospital_id_by_phone_number_id(pnid)
        if resolved is not None and resolved != hospital_id:
            raise APIError("Webhook metadata phone_number_id does not match this hospital.", 403)

    summary = process_whatsapp_webhook_payload(payload, scoped_hospital_id=hospital_id)
    return jsonify({"status": "ok", "routed_hospital_id": hospital_id, **summary}), 200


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
