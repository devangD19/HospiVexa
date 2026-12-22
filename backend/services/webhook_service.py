import hashlib
import json
from mysql.connector import IntegrityError
from config.settings import Config
from database.db import db_cursor
from services.campaign_service import refresh_campaign_counters
from services.patient_service import log_consent_change
from services.validation import normalize_phone_number
from services.whatsapp_service import record_webhook_activity

# Monotonic delivery progress ranks. 'failed' is handled explicitly so late
# webhooks never downgrade 'delivered'/'read' and late 'sent' never overwrites 'failed'.
DELIVERY_PROGRESS_RANK = {
    "pending": 0,
    "skipped_opt_out": 0,
    "queued": 1,
    "sent": 2,
    "delivered": 3,
    "read": 4,
}


def should_apply_status_transition(current_status, incoming_status):
    """Return True if transitioning recipient delivery_status is valid."""
    if current_status == incoming_status:
        return False
    if incoming_status == "failed":
        return current_status in {"pending", "queued", "sent"}
    if current_status == "failed":
        # Allow genuine late delivery/read confirmations, but never downgrade to 'sent'
        return incoming_status in {"delivered", "read"}
    return DELIVERY_PROGRESS_RANK.get(incoming_status, -1) > DELIVERY_PROGRESS_RANK.get(
        current_status, -1
    )


def _make_event_key(prefix, raw_id, obj):
    """Build deterministic SHA-256 idempotency key for a webhook event."""
    if raw_id:
        basis = f"{prefix}:{raw_id}"
    else:
        basis = f"{prefix}:{json.dumps(obj, sort_keys=True, default=str)}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def _claim_webhook_event(hospital_id, event_key, event_type):
    """Insert event_key into webhook_events; return False if already processed (idempotent)."""
    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                INSERT INTO webhook_events (hospital_id, event_key, event_type)
                VALUES (%s, %s, %s)
                """,
                (hospital_id, event_key, event_type),
            )
        return True
    except IntegrityError:
        return False


def process_status_event(status_obj, scoped_hospital_id=None):
    """Update recipient delivery status and campaign totals from a Meta status webhook."""
    wamid = status_obj.get("id")
    new_status = (status_obj.get("status") or "").strip().lower()
    if not wamid or new_status not in {"sent", "delivered", "read", "failed"}:
        return "ignored"

    ts = str(status_obj.get("timestamp") or "")
    event_key = _make_event_key("status", f"{wamid}:{new_status}:{ts}", status_obj)
    if not _claim_webhook_event(scoped_hospital_id, event_key, "status"):
        return "duplicate"

    errors = status_obj.get("errors") or []
    error_code = str(errors[0].get("code")) if errors else None
    error_message = (errors[0].get("title") or errors[0].get("message")) if errors else None

    with db_cursor(commit=True) as cur:
        if scoped_hospital_id is not None:
            cur.execute(
                """
                SELECT cr.id, cr.campaign_id, cr.patient_id, cr.delivery_status, c.hospital_id
                FROM campaign_recipients cr
                JOIN campaigns c ON cr.campaign_id = c.id
                WHERE cr.whatsapp_message_id = %s AND c.hospital_id = %s
                LIMIT 1
                """,
                (wamid, scoped_hospital_id),
            )
        else:
            cur.execute(
                """
                SELECT cr.id, cr.campaign_id, cr.patient_id, cr.delivery_status, c.hospital_id
                FROM campaign_recipients cr
                JOIN campaigns c ON cr.campaign_id = c.id
                WHERE cr.whatsapp_message_id = %s
                LIMIT 1
                """,
                (wamid,),
            )
        recipient = cur.fetchone()

        hospital_id = recipient["hospital_id"] if recipient else scoped_hospital_id
        campaign_id = recipient["campaign_id"] if recipient else None
        recipient_id = recipient["id"] if recipient else None
        patient_id = recipient["patient_id"] if recipient else None

        if recipient and should_apply_status_transition(recipient["delivery_status"], new_status):
            cur.execute(
                """
                UPDATE campaign_recipients
                SET delivery_status = %s,
                    sent_at = IF(%s = 'sent' AND sent_at IS NULL, NOW(), sent_at),
                    delivered_at = IF(%s = 'delivered' AND delivered_at IS NULL, NOW(), delivered_at),
                    read_at = IF(%s = 'read' AND read_at IS NULL, NOW(), read_at),
                    error_code = IF(%s = 'failed', COALESCE(%s, error_code), error_code),
                    error_message = IF(%s = 'failed', COALESCE(%s, error_message), error_message)
                WHERE id = %s
                """,
                (
                    new_status,
                    new_status,
                    new_status,
                    new_status,
                    new_status,
                    error_code,
                    new_status,
                    error_message,
                    recipient_id,
                ),
            )
            refresh_campaign_counters(cur, campaign_id)

        cur.execute(
            """
            INSERT INTO message_logs
                (hospital_id, campaign_id, recipient_id, patient_id, whatsapp_message_id,
                 direction, event_type, status, payload_json)
            VALUES (%s, %s, %s, %s, %s, 'webhook_status', %s, %s, %s)
            """,
            (
                hospital_id,
                campaign_id,
                recipient_id,
                patient_id,
                wamid,
                new_status,
                new_status,
                json.dumps(status_obj),
            ),
        )
    return "processed"


def process_inbound_message(message_obj, scoped_hospital_id=None):
    """Record inbound WhatsApp messages and handle explicit STOP / START consent replies.

    When scoped_hospital_id is known (from verified Meta phone_number_id routing),
    matching and consent updates are strictly confined to that hospital!
    """
    raw_from = message_obj.get("from", "")
    text_body = ((message_obj.get("text") or {}).get("body") or "").strip()
    wamid = message_obj.get("id")

    event_key = _make_event_key("inbound", wamid, message_obj)
    if not _claim_webhook_event(scoped_hospital_id, event_key, "message"):
        return {"patient_id": None, "event_type": "duplicate", "duplicate": True}

    try:
        normalized_phone = normalize_phone_number(raw_from)
    except Exception:
        normalized_phone = raw_from

    normalized_text = text_body.lower()
    is_opt_out = normalized_text in Config.WEBHOOK_OPT_OUT_KEYWORDS
    is_opt_in = normalized_text in Config.WEBHOOK_OPT_IN_KEYWORDS
    patient_id = None
    hospital_id = scoped_hospital_id

    with db_cursor(commit=True) as cur:
        if scoped_hospital_id is not None:
            cur.execute(
                "SELECT id, hospital_id, consent_status FROM patients WHERE hospital_id = %s AND phone_number = %s AND deleted_at IS NULL LIMIT 1",
                (scoped_hospital_id, normalized_phone),
            )
        else:
            cur.execute(
                "SELECT id, hospital_id, consent_status FROM patients WHERE phone_number = %s AND deleted_at IS NULL LIMIT 1",
                (normalized_phone,),
            )
        patient = cur.fetchone()
        if patient:
            patient_id = patient["id"]
            hospital_id = patient["hospital_id"]
            if is_opt_out and patient["consent_status"] != "opted_out":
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
                    hospital_id=hospital_id,
                )
            elif is_opt_in and patient["consent_status"] != "opted_in":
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
                    hospital_id=hospital_id,
                )

        if is_opt_out:
            event_type = "opt_out"
        elif is_opt_in:
            event_type = "opt_in"
        else:
            event_type = "inbound_message"

        cur.execute(
            """
            INSERT INTO message_logs
                (hospital_id, patient_id, whatsapp_message_id, direction, event_type, status, payload_json)
            VALUES (%s, %s, %s, 'inbound', %s, 'received', %s)
            """,
            (hospital_id, patient_id, wamid, event_type, json.dumps(message_obj)),
        )
    return {"patient_id": patient_id, "event_type": event_type}


def process_whatsapp_webhook_payload(payload, scoped_hospital_id=None):
    """Parse Meta WhatsApp Cloud API webhook notification envelope idempotently."""
    statuses_processed = 0
    messages_processed = 0
    duplicates_skipped = 0

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for status_obj in value.get("statuses", []):
                outcome = process_status_event(status_obj, scoped_hospital_id=scoped_hospital_id)
                if outcome == "processed":
                    statuses_processed += 1
                elif outcome == "duplicate":
                    duplicates_skipped += 1
            for message_obj in value.get("messages", []):
                outcome = process_inbound_message(message_obj, scoped_hospital_id=scoped_hospital_id)
                if outcome.get("duplicate"):
                    duplicates_skipped += 1
                else:
                    messages_processed += 1

    if scoped_hospital_id is not None and (statuses_processed or messages_processed or duplicates_skipped):
        record_webhook_activity(scoped_hospital_id)

    return {
        "statuses_processed": statuses_processed,
        "messages_processed": messages_processed,
        "duplicates_skipped": duplicates_skipped,
    }


def list_message_logs(hospital_id, campaign_id=None, direction=None, limit=50):
    """Fetch recent message_logs entries strictly scoped to hospital_id."""
    where_clauses = ["ml.hospital_id = %s"]
    params = [hospital_id]

    if campaign_id is not None:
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
            tuple(params + [min(max(1, int(limit)), 200)]),
        )
        return cur.fetchall()
