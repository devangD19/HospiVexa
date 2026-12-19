import json
from database.db import db_cursor
from services.campaign_service import refresh_campaign_counters
from services.patient_service import log_consent_change
from services.validation import normalize_phone_number

STATUS_RANK = {
    "pending": 0,
    "queued": 1,
    "sent": 2,
    "delivered": 3,
    "read": 4,
    "failed": 2,
}
OPT_OUT_KEYWORDS = {"stop", "unsubscribe", "opt out", "opt-out", "cancel"}
OPT_IN_KEYWORDS = {"start", "subscribe", "opt in", "opt-in"}


def process_status_event(status_obj):
    """Update recipient delivery status and campaign totals from a Meta status webhook."""
    wamid = status_obj.get("id")
    new_status = (status_obj.get("status") or "").strip().lower()
    if not wamid or new_status not in {"sent", "delivered", "read", "failed"}:
        return False

    errors = status_obj.get("errors") or []
    error_code = str(errors[0].get("code")) if errors else None
    error_message = (errors[0].get("title") or errors[0].get("message")) if errors else None

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT id, campaign_id, patient_id, delivery_status
            FROM campaign_recipients
            WHERE whatsapp_message_id = %s
            LIMIT 1
            """,
            (wamid,),
        )
        recipient = cur.fetchone()

        campaign_id = recipient["campaign_id"] if recipient else None
        recipient_id = recipient["id"] if recipient else None
        patient_id = recipient["patient_id"] if recipient else None

        if recipient:
            current_rank = STATUS_RANK.get(recipient["delivery_status"], 0)
            incoming_rank = STATUS_RANK.get(new_status, 0)
            if incoming_rank >= current_rank or new_status == "failed":
                cur.execute(
                    """
                    UPDATE campaign_recipients
                    SET delivery_status = %s,
                        sent_at = IF(%s = 'sent' AND sent_at IS NULL, NOW(), sent_at),
                        delivered_at = IF(%s = 'delivered' AND delivered_at IS NULL, NOW(), delivered_at),
                        read_at = IF(%s = 'read' AND read_at IS NULL, NOW(), read_at),
                        error_code = COALESCE(%s, error_code),
                        error_message = COALESCE(%s, error_message)
                    WHERE id = %s
                    """,
                    (
                        new_status,
                        new_status,
                        new_status,
                        new_status,
                        error_code,
                        error_message,
                        recipient_id,
                    ),
                )
            refresh_campaign_counters(cur, campaign_id)

        cur.execute(
            """
            INSERT INTO message_logs
                (campaign_id, recipient_id, patient_id, whatsapp_message_id,
                 direction, event_type, status, payload_json)
            VALUES (%s, %s, %s, %s, 'webhook_status', %s, %s, %s)
            """,
            (
                campaign_id,
                recipient_id,
                patient_id,
                wamid,
                new_status,
                new_status,
                json.dumps(status_obj),
            ),
        )
    return True


def process_inbound_message(message_obj):
    """Record inbound WhatsApp messages and automatically handle STOP / START consent replies."""
    raw_from = message_obj.get("from", "")
    text_body = ((message_obj.get("text") or {}).get("body") or "").strip()
    wamid = message_obj.get("id")

    try:
        normalized_phone = normalize_phone_number(raw_from)
    except Exception:
        normalized_phone = raw_from

    normalized_text = text_body.lower()
    patient_id = None

    with db_cursor(commit=True) as cur:
        cur.execute(
            "SELECT id, consent_status FROM patients WHERE phone_number = %s LIMIT 1",
            (normalized_phone,),
        )
        patient = cur.fetchone()
        if patient:
            patient_id = patient["id"]
            if normalized_text in OPT_OUT_KEYWORDS and patient["consent_status"] != "opted_out":
                cur.execute(
                    """
                    UPDATE patients
                    SET consent_status = 'opted_out',
                        consent_updated_at = CURRENT_TIMESTAMP,
                        opt_out_reason = %s
                    WHERE id = %s
                    """,
                    (f"WhatsApp reply: {text_body[:100]}", patient_id),
                )
                log_consent_change(
                    cur,
                    patient_id=patient_id,
                    previous_status=patient["consent_status"],
                    new_status="opted_out",
                    source="whatsapp_webhook",
                    reason=f"Inbound reply: {text_body[:100]}",
                    changed_by=None,
                )
            elif normalized_text in OPT_IN_KEYWORDS and patient["consent_status"] != "opted_in":
                cur.execute(
                    """
                    UPDATE patients
                    SET consent_status = 'opted_in',
                        consent_updated_at = CURRENT_TIMESTAMP,
                        opt_out_reason = NULL
                    WHERE id = %s
                    """,
                    (patient_id,),
                )
                log_consent_change(
                    cur,
                    patient_id=patient_id,
                    previous_status=patient["consent_status"],
                    new_status="opted_in",
                    source="whatsapp_webhook",
                    reason=f"Inbound reply: {text_body[:100]}",
                    changed_by=None,
                )

        event_type = "opt_out" if normalized_text in OPT_OUT_KEYWORDS else "inbound_message"
        cur.execute(
            """
            INSERT INTO message_logs
                (patient_id, whatsapp_message_id, direction, event_type, status, payload_json)
            VALUES (%s, %s, 'inbound', %s, 'received', %s)
            """,
            (patient_id, wamid, event_type, json.dumps(message_obj)),
        )
    return {"patient_id": patient_id, "event_type": event_type}


def process_whatsapp_webhook_payload(payload):
    """Parse Meta WhatsApp Cloud API webhook notification envelope."""
    statuses_processed = 0
    messages_processed = 0

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for status_obj in value.get("statuses", []):
                if process_status_event(status_obj):
                    statuses_processed += 1
            for message_obj in value.get("messages", []):
                process_inbound_message(message_obj)
                messages_processed += 1

    return {
        "statuses_processed": statuses_processed,
        "messages_processed": messages_processed,
    }


def list_message_logs(campaign_id=None, direction=None, limit=50):
    """Fetch recent message_logs entries with optional campaign/direction filter."""
    where_clauses = []
    params = []

    if campaign_id:
        where_clauses.append("ml.campaign_id = %s")
        params.append(int(campaign_id))
    if direction:
        where_clauses.append("ml.direction = %s")
        params.append(direction.strip())

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    with db_cursor() as cur:
        cur.execute(
            f"""
            SELECT ml.*, p.full_name AS patient_name, p.phone_number AS patient_phone,
                   c.name AS campaign_name
            FROM message_logs ml
            LEFT JOIN patients p ON ml.patient_id = p.id
            LEFT JOIN campaigns c ON ml.campaign_id = c.id
            {where_sql}
            ORDER BY ml.id DESC
            LIMIT %s
            """,
            tuple(params + [min(max(1, limit), 200)]),
        )
        return cur.fetchall()
