"""Durable MySQL-backed WhatsApp message dispatch queue (no Redis/Celery required).

Uses SELECT ... FOR UPDATE SKIP LOCKED for atomic job claiming across workers,
strict campaign-status guards so paused/cancelled campaigns are never dispatched,
bounded exponential backoff on retryable errors, explicit handling of ambiguous
ReadTimeout outcomes, and stale-lock recovery after worker restarts.
"""

import json
import logging
import uuid
from config.settings import Config
from database.db import db_cursor, get_db_connection
from services.errors import APIError
from services.validation import normalize_phone_number
from services.whatsapp_service import send_template_message

logger = logging.getLogger(__name__)


def _unpack_vars(raw_vars):
    if isinstance(raw_vars, str):
        try:
            parsed = json.loads(raw_vars)
        except json.JSONDecodeError:
            parsed = []
    else:
        parsed = raw_vars

    if isinstance(parsed, dict):
        return list(parsed.get("header") or []), list(parsed.get("body") or [])
    if isinstance(parsed, list):
        return [], parsed
    return [], []


def refresh_campaign_queue_counters(cur, campaign_id):
    """Recompute accurate aggregate counts on campaigns from campaign_recipients."""
    cur.execute(
        """
        SELECT
            COUNT(*) AS total_rows,
            SUM(delivery_status IN ('sent', 'delivered', 'read')) AS sent_count,
            SUM(delivery_status IN ('delivered', 'read')) AS delivered_count,
            SUM(delivery_status = 'read') AS read_count,
            SUM(delivery_status = 'failed') AS failed_count,
            SUM(delivery_status = 'uncertain') AS uncertain_count,
            SUM(delivery_status IN ('skipped_opt_out', 'skipped_invalid')) AS skipped_count,
            SUM(delivery_status = 'cancelled') AS cancelled_count,
            SUM(delivery_status = 'simulated') AS simulated_count,
            SUM(delivery_status IN ('pending', 'queued')) AS queued_count
        FROM campaign_recipients
        WHERE campaign_id = %s
        """,
        (campaign_id,),
    )
    c = cur.fetchone() or {}
    skipped = int(c.get("skipped_count") or 0)
    total_rows = int(c.get("total_rows") or 0)
    eligible = max(0, total_rows - skipped)
    cur.execute(
        """
        UPDATE campaigns
        SET sent_count = %s,
            delivered_count = %s,
            read_count = %s,
            failed_count = %s,
            uncertain_count = %s,
            skipped_count = %s,
            cancelled_count = %s,
            simulated_count = %s,
            queued_count = %s,
            eligible_count = %s,
            excluded_count = %s
        WHERE id = %s
        """,
        (
            int(c.get("sent_count") or 0),
            int(c.get("delivered_count") or 0),
            int(c.get("read_count") or 0),
            int(c.get("failed_count") or 0),
            int(c.get("uncertain_count") or 0),
            skipped,
            int(c.get("cancelled_count") or 0),
            int(c.get("simulated_count") or 0),
            int(c.get("queued_count") or 0),
            eligible,
            skipped,
            campaign_id,
        ),
    )


def enqueue_campaign_jobs(hospital_id, campaign_id, max_attempts=None):
    """Idempotently persist one dispatch_jobs row per pending recipient."""
    attempts_limit = int(Config.DISPATCH_JOB_MAX_ATTEMPTS if max_attempts is None else max_attempts)
    enqueued = 0
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT id, patient_id
            FROM campaign_recipients
            WHERE campaign_id = %s AND delivery_status = 'pending'
            ORDER BY id ASC
            """,
            (campaign_id,),
        )
        pending_rows = cur.fetchall()

        for row in pending_rows:
            cur.execute(
                """
                INSERT INTO dispatch_jobs
                    (hospital_id, campaign_id, recipient_id, patient_id, status, max_attempts, next_attempt_at)
                VALUES (%s, %s, %s, %s, 'queued', %s, UTC_TIMESTAMP())
                ON DUPLICATE KEY UPDATE id = id
                """,
                (hospital_id, campaign_id, row["id"], row["patient_id"], attempts_limit),
            )
            if cur.rowcount == 1:
                enqueued += 1
            cur.execute(
                "UPDATE campaign_recipients SET delivery_status = 'queued' WHERE id = %s AND delivery_status = 'pending'",
                (row["id"],),
            )

        refresh_campaign_queue_counters(cur, campaign_id)
    return enqueued


def cancel_pending_jobs(cur, campaign_id):
    """Cancel remaining unsent queued jobs and pending recipients without touching accepted sends."""
    cur.execute(
        """
        UPDATE dispatch_jobs
        SET status = 'cancelled',
            claim_token = NULL,
            locked_at = NULL,
            error_message = 'Campaign cancelled before dispatch'
        WHERE campaign_id = %s AND status = 'queued'
        """,
        (campaign_id,),
    )
    cancelled_jobs = cur.rowcount
    cur.execute(
        """
        UPDATE campaign_recipients
        SET delivery_status = 'cancelled',
            error_message = 'Campaign cancelled before dispatch'
        WHERE campaign_id = %s AND delivery_status IN ('pending', 'queued')
        """,
        (campaign_id,),
    )
    refresh_campaign_queue_counters(cur, campaign_id)
    return cancelled_jobs


def recover_stale_processing_jobs(stale_seconds=None):
    """Return jobs left in 'processing' after a crash/restart back to 'queued'."""
    seconds = int(Config.DISPATCH_STALE_LOCK_SECONDS if stale_seconds is None else stale_seconds)
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE dispatch_jobs
            SET status = 'queued',
                claim_token = NULL,
                locked_at = NULL,
                next_attempt_at = UTC_TIMESTAMP()
            WHERE status = 'processing'
              AND locked_at IS NOT NULL
              AND locked_at < DATE_SUB(UTC_TIMESTAMP(), INTERVAL %s SECOND)
              AND is_permanent_error = FALSE
              AND is_ambiguous = FALSE
              AND attempts < max_attempts
            """,
            (seconds,),
        )
        recovered = cur.rowcount
    return recovered


def claim_next_jobs(batch_size=10, hospital_id=None, campaign_id=None):
    """Atomically claim due dispatch_jobs strictly for 'running' campaigns using FOR UPDATE SKIP LOCKED.

    Fetches active 'running' campaign IDs first so the locking query runs directly on
    dispatch_jobs with zero JOIN/filesort interference in MySQL 8 InnoDB.
    """
    claim_token = uuid.uuid4().hex
    with db_cursor() as cur:
        c_clauses = ["status = 'running'"]
        c_params = []
        if hospital_id is not None:
            c_clauses.append("hospital_id = %s")
            c_params.append(int(hospital_id))
        if campaign_id is not None:
            c_clauses.append("id = %s")
            c_params.append(int(campaign_id))
        cur.execute(
            f"SELECT id FROM campaigns WHERE {' AND '.join(c_clauses)}",
            tuple(c_params),
        )
        running_ids = [r["id"] for r in cur.fetchall()]
    if not running_ids:
        return []

    id_placeholders = ", ".join(["%s"] * len(running_ids))
    clauses = [
        "status = 'queued'",
        "next_attempt_at <= UTC_TIMESTAMP()",
        "is_permanent_error = FALSE",
        "is_ambiguous = FALSE",
        f"campaign_id IN ({id_placeholders})",
    ]
    params = list(running_ids)
    if hospital_id is not None:
        clauses.append("hospital_id = %s")
        params.append(int(hospital_id))

    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(
            f"""
            SELECT id, hospital_id, campaign_id, recipient_id, patient_id, attempts, max_attempts
            FROM dispatch_jobs
            WHERE {' AND '.join(clauses)}
            ORDER BY id ASC
            LIMIT %s
            FOR UPDATE SKIP LOCKED
            """,
            tuple(params + [max(1, min(int(batch_size), 100))]),
        )
        jobs = cur.fetchall()
        if not jobs:
            conn.commit()
            return []

        job_ids = [j["id"] for j in jobs]
        placeholders = ", ".join(["%s"] * len(job_ids))
        cur.execute(
            f"""
            UPDATE dispatch_jobs
            SET status = 'processing',
                claim_token = %s,
                locked_at = UTC_TIMESTAMP(),
                attempts = attempts + 1
            WHERE id IN ({placeholders})
            """,
            tuple([claim_token] + job_ids),
        )
        conn.commit()

        for j in jobs:
            j["attempts"] = int(j["attempts"]) + 1
            j["claim_token"] = claim_token
        return jobs
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        if conn.is_connected():
            conn.close()


def _finalize_campaign_if_done(cur, campaign_id):
    cur.execute(
        """
        SELECT COUNT(*) AS remaining
        FROM dispatch_jobs
        WHERE campaign_id = %s AND status IN ('queued', 'processing')
        """,
        (campaign_id,),
    )
    remaining = int((cur.fetchone() or {}).get("remaining") or 0)
    refresh_campaign_queue_counters(cur, campaign_id)

    if remaining == 0:
        cur.execute(
            "SELECT hospital_id, sent_count, simulated_count, failed_count, uncertain_count, status FROM campaigns WHERE id = %s",
            (campaign_id,),
        )
        row = cur.fetchone()
        if row and row["status"] == "running":
            has_success = (int(row["sent_count"] or 0) + int(row.get("simulated_count") or 0)) > 0
            has_problem = (int(row["failed_count"] or 0) + int(row.get("uncertain_count") or 0)) > 0
            final_status = "failed" if (not has_success and has_problem) else "completed"
            cur.execute(
                """
                UPDATE campaigns
                SET status = %s,
                    completed_at = NOW(),
                    claim_token = NULL,
                    claimed_at = NULL
                WHERE id = %s
                """,
                (final_status, campaign_id),
            )
            cur.execute(
                """
                INSERT INTO campaign_events (hospital_id, campaign_id, actor_id, event_type, message)
                VALUES (%s, %s, NULL, %s, %s)
                """,
                (
                    row["hospital_id"],
                    campaign_id,
                    final_status,
                    f"Campaign finished with status '{final_status}' (sent={row['sent_count']}, simulated={row['simulated_count']}, failed={row['failed_count']}, uncertain={row.get('uncertain_count') or 0}).",
                ),
            )


def process_claimed_job(job, backoff_base_seconds=30):
    """Execute one atomically claimed dispatch job safely with full pre-send rechecks."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT c.status AS campaign_status,
                   cr.phone_number, cr.rendered_variables_json,
                   p.consent_status, p.deleted_at,
                   t.name AS template_name, t.language_code AS template_language,
                   t.approval_status AS template_approval_status,
                   t.is_archived AS template_is_archived
            FROM campaign_recipients cr
            JOIN patients p ON cr.patient_id = p.id
            JOIN campaigns c ON cr.campaign_id = c.id
            JOIN whatsapp_templates t ON c.template_id = t.id
            WHERE cr.id = %s AND c.hospital_id = %s
            LIMIT 1
            """,
            (job["recipient_id"], job["hospital_id"]),
        )
        ctx = cur.fetchone()

    if not ctx:
        with db_cursor(commit=True) as cur:
            cur.execute(
                "UPDATE dispatch_jobs SET status = 'skipped', claim_token = NULL, locked_at = NULL, error_message = 'Recipient not found' WHERE id = %s AND claim_token = %s",
                (job["id"], job["claim_token"]),
            )
            _finalize_campaign_if_done(cur, job["campaign_id"])
        return "skipped"

    # Respect concurrent pause / cancel before making any outbound API call
    if ctx["campaign_status"] == "cancelled":
        with db_cursor(commit=True) as cur:
            cur.execute(
                "UPDATE dispatch_jobs SET status = 'cancelled', claim_token = NULL, locked_at = NULL, error_message = 'Campaign cancelled before dispatch' WHERE id = %s AND claim_token = %s",
                (job["id"], job["claim_token"]),
            )
            cur.execute(
                "UPDATE campaign_recipients SET delivery_status = 'cancelled', error_message = 'Campaign cancelled before dispatch' WHERE id = %s AND delivery_status IN ('pending', 'queued')",
                (job["recipient_id"],),
            )
            refresh_campaign_queue_counters(cur, job["campaign_id"])
        return "cancelled"

    if ctx["campaign_status"] == "paused":
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                UPDATE dispatch_jobs
                SET status = 'queued', claim_token = NULL, locked_at = NULL,
                    attempts = GREATEST(0, attempts - 1)
                WHERE id = %s AND claim_token = %s
                """,
                (job["id"], job["claim_token"]),
            )
            refresh_campaign_queue_counters(cur, job["campaign_id"])
        return "paused"

    # Recheck patient eligibility (subscription + not archived) immediately before sending
    if ctx["deleted_at"] is not None or ctx["consent_status"] != "opted_in":
        reason = "Patient archived before dispatch" if ctx["deleted_at"] is not None else "Patient unsubscribed before dispatch"
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                UPDATE dispatch_jobs
                SET status = 'skipped', claim_token = NULL, locked_at = NULL, error_message = %s
                WHERE id = %s AND claim_token = %s
                """,
                (reason, job["id"], job["claim_token"]),
            )
            cur.execute(
                """
                UPDATE campaign_recipients
                SET delivery_status = 'skipped_opt_out', error_message = %s, exclusion_reason = %s,
                    last_attempt_at = UTC_TIMESTAMP()
                WHERE id = %s
                """,
                (reason, reason, job["recipient_id"]),
            )
            _finalize_campaign_if_done(cur, job["campaign_id"])
        return "skipped"

    # Validate phone number format right before dispatch
    try:
        clean_phone = normalize_phone_number(ctx["phone_number"])
    except APIError:
        reason = "Invalid or missing phone number at dispatch time"
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                UPDATE dispatch_jobs
                SET status = 'skipped', is_permanent_error = TRUE, claim_token = NULL, locked_at = NULL,
                    error_code = 'INVALID_PHONE', error_message = %s
                WHERE id = %s AND claim_token = %s
                """,
                (reason, job["id"], job["claim_token"]),
            )
            cur.execute(
                """
                UPDATE campaign_recipients
                SET delivery_status = 'skipped_invalid', error_code = 'INVALID_PHONE',
                    error_message = %s, exclusion_reason = %s, last_attempt_at = UTC_TIMESTAMP()
                WHERE id = %s
                """,
                (reason, reason, job["recipient_id"]),
            )
            _finalize_campaign_if_done(cur, job["campaign_id"])
        return "skipped"

    if ctx["template_is_archived"] or ctx["template_approval_status"] != "APPROVED":
        msg = "Template is archived." if ctx["template_is_archived"] else f"Template is '{ctx['template_approval_status']}', not 'APPROVED'."
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                UPDATE dispatch_jobs
                SET status = 'failed', is_permanent_error = TRUE, claim_token = NULL, locked_at = NULL,
                    error_code = 'TEMPLATE_NOT_APPROVED', error_message = %s
                WHERE id = %s AND claim_token = %s
                """,
                (msg, job["id"], job["claim_token"]),
            )
            cur.execute(
                """
                UPDATE campaign_recipients
                SET delivery_status = 'failed', error_code = 'TEMPLATE_NOT_APPROVED', error_message = %s,
                    last_attempt_at = UTC_TIMESTAMP()
                WHERE id = %s
                """,
                (msg, job["recipient_id"]),
            )
            _finalize_campaign_if_done(cur, job["campaign_id"])
        return "failed"

    header_params, body_params = _unpack_vars(ctx["rendered_variables_json"])
    result = send_template_message(
        to_phone=clean_phone,
        template_name=ctx["template_name"],
        language_code=ctx["template_language"],
        body_parameters=body_params,
        header_parameters=header_params,
        hospital_id=job["hospital_id"],
        max_retries=0,  # Queue manages retries + backoff durably in MySQL
    )

    with db_cursor(commit=True) as cur:
        if result["success"] and result.get("simulated"):
            # Demo mode: NEVER mark simulated dispatches as genuinely 'sent' or 'delivered'.
            cur.execute(
                """
                UPDATE dispatch_jobs
                SET status = 'simulated', whatsapp_message_id = %s, claim_token = NULL, locked_at = NULL,
                    error_code = NULL, error_message = NULL
                WHERE id = %s AND claim_token = %s
                """,
                (result["message_id"], job["id"], job["claim_token"]),
            )
            cur.execute(
                """
                UPDATE campaign_recipients
                SET delivery_status = 'simulated', whatsapp_message_id = %s, sent_at = NULL,
                    retry_count = %s, last_attempt_at = UTC_TIMESTAMP(),
                    error_code = NULL, error_message = NULL
                WHERE id = %s
                """,
                (result["message_id"], max(0, job["attempts"] - 1), job["recipient_id"]),
            )
            cur.execute(
                """
                INSERT INTO message_logs
                    (hospital_id, campaign_id, recipient_id, patient_id, whatsapp_message_id,
                     direction, event_type, status, is_simulated, payload_json)
                VALUES (%s, %s, %s, %s, %s, 'outbound', 'simulated_send', 'simulated', TRUE, %s)
                """,
                (
                    job["hospital_id"],
                    job["campaign_id"],
                    job["recipient_id"],
                    job["patient_id"],
                    result["message_id"],
                    json.dumps(result.get("response") or result["payload"]),
                ),
            )
            _finalize_campaign_if_done(cur, job["campaign_id"])
            return "simulated"

        if result["success"]:
            # Meta HTTP acceptance means 'sent', NOT necessarily 'delivered' (webhooks update delivered/read).
            cur.execute(
                """
                UPDATE dispatch_jobs
                SET status = 'sent', whatsapp_message_id = %s, claim_token = NULL, locked_at = NULL,
                    error_code = NULL, error_message = NULL
                WHERE id = %s AND claim_token = %s
                """,
                (result["message_id"], job["id"], job["claim_token"]),
            )
            cur.execute(
                """
                UPDATE campaign_recipients
                SET delivery_status = 'sent', whatsapp_message_id = %s, sent_at = NOW(),
                    retry_count = %s, last_attempt_at = UTC_TIMESTAMP(),
                    error_code = NULL, error_message = NULL
                WHERE id = %s
                """,
                (result["message_id"], max(0, job["attempts"] - 1), job["recipient_id"]),
            )
            cur.execute(
                """
                INSERT INTO message_logs
                    (hospital_id, campaign_id, recipient_id, patient_id, whatsapp_message_id,
                     direction, event_type, status, payload_json)
                VALUES (%s, %s, %s, %s, %s, 'outbound', 'send_attempt', 'sent', %s)
                """,
                (
                    job["hospital_id"],
                    job["campaign_id"],
                    job["recipient_id"],
                    job["patient_id"],
                    result["message_id"],
                    json.dumps(result.get("response") or result["payload"]),
                ),
            )
            _finalize_campaign_if_done(cur, job["campaign_id"])
            return "sent"

        err_code = str(result.get("error_code") or "SEND_ERROR")[:50]
        err_msg = str(result.get("error_message") or "Send failed")[:500]

        # Ambiguous network timeout (request may have reached Meta): do NOT blindly auto-retry!
        if result.get("ambiguous"):
            cur.execute(
                """
                UPDATE dispatch_jobs
                SET status = 'uncertain', is_ambiguous = TRUE, is_permanent_error = FALSE,
                    claim_token = NULL, locked_at = NULL, error_code = %s, error_message = %s
                WHERE id = %s AND claim_token = %s
                """,
                (err_code, err_msg, job["id"], job["claim_token"]),
            )
            cur.execute(
                """
                UPDATE campaign_recipients
                SET delivery_status = 'uncertain', retry_count = %s, error_code = %s,
                    error_message = %s, last_attempt_at = UTC_TIMESTAMP()
                WHERE id = %s
                """,
                (max(0, job["attempts"] - 1), err_code, err_msg, job["recipient_id"]),
            )
            cur.execute(
                """
                INSERT INTO message_logs
                    (hospital_id, campaign_id, recipient_id, patient_id, whatsapp_message_id,
                     direction, event_type, status, payload_json)
                VALUES (%s, %s, %s, %s, NULL, 'outbound', 'send_ambiguous', 'uncertain', %s)
                """,
                (
                    job["hospital_id"],
                    job["campaign_id"],
                    job["recipient_id"],
                    job["patient_id"],
                    json.dumps({"error_code": err_code, "error_message": err_msg, "ambiguous": True}),
                ),
            )
            _finalize_campaign_if_done(cur, job["campaign_id"])
            return "uncertain"

        is_permanent = bool(result.get("permanent", False))
        can_retry = (not is_permanent) and (job["attempts"] < job["max_attempts"])

        if can_retry:
            delay_seconds = max(1, int(backoff_base_seconds * (2 ** max(0, job["attempts"] - 1))))
            cur.execute(
                """
                UPDATE dispatch_jobs
                SET status = 'queued',
                    claim_token = NULL,
                    locked_at = NULL,
                    error_code = %s,
                    error_message = %s,
                    next_attempt_at = DATE_ADD(UTC_TIMESTAMP(), INTERVAL %s SECOND)
                WHERE id = %s AND claim_token = %s
                """,
                (err_code, err_msg, delay_seconds, job["id"], job["claim_token"]),
            )
            cur.execute(
                """
                UPDATE campaign_recipients
                SET retry_count = %s, error_code = %s, error_message = %s, last_attempt_at = UTC_TIMESTAMP()
                WHERE id = %s
                """,
                (job["attempts"], err_code, err_msg, job["recipient_id"]),
            )
            return "retried"

        cur.execute(
            """
            UPDATE dispatch_jobs
            SET status = 'failed', is_permanent_error = %s, claim_token = NULL, locked_at = NULL,
                error_code = %s, error_message = %s
            WHERE id = %s AND claim_token = %s
            """,
            (is_permanent, err_code, err_msg, job["id"], job["claim_token"]),
        )
        cur.execute(
            """
            UPDATE campaign_recipients
            SET delivery_status = 'failed', retry_count = %s, error_code = %s, error_message = %s,
                last_attempt_at = UTC_TIMESTAMP()
            WHERE id = %s
            """,
            (max(0, job["attempts"] - 1), err_code, err_msg, job["recipient_id"]),
        )
        cur.execute(
            """
            INSERT INTO message_logs
                (hospital_id, campaign_id, recipient_id, patient_id, whatsapp_message_id,
                 direction, event_type, status, payload_json)
            VALUES (%s, %s, %s, %s, NULL, 'outbound', 'send_attempt', 'failed', %s)
            """,
            (
                job["hospital_id"],
                job["campaign_id"],
                job["recipient_id"],
                job["patient_id"],
                json.dumps({"error_code": err_code, "error_message": err_msg, "permanent": is_permanent}),
            ),
        )
        _finalize_campaign_if_done(cur, job["campaign_id"])
        return "failed"


def retry_failed_jobs(hospital_id, campaign_id, recipient_ids=None, max_extra_attempts=1):
    """Safely re-queue eligible temporary failed jobs without duplicating dispatch_jobs rows.

    Always rechecks patient subscription status, archive status, and template approval.
    Never automatically retries permanent failures or ambiguous uncertain outcomes.
    """
    extra = max(1, min(int(max_extra_attempts or 1), 3))
    retried = 0
    skipped_unsubscribed = 0
    skipped_permanent = 0
    skipped_archived = 0

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT c.id, c.status, t.approval_status, t.is_archived
            FROM campaigns c
            JOIN whatsapp_templates t ON c.template_id = t.id
            WHERE c.id = %s AND c.hospital_id = %s
            LIMIT 1
            """,
            (campaign_id, hospital_id),
        )
        camp = cur.fetchone()
        if not camp:
            raise APIError("Campaign not found.", 404)
        if camp["is_archived"] or camp["approval_status"] != "APPROVED":
            raise APIError("Cannot retry: campaign template must be active and APPROVED.", 400)
        if camp["status"] == "cancelled":
            raise APIError("Cancelled campaigns cannot retry failed messages. Duplicate the campaign instead.", 400)

        where = ["dj.hospital_id = %s", "dj.campaign_id = %s", "dj.status = 'failed'"]
        params = [hospital_id, campaign_id]
        if recipient_ids:
            clean_ids = [int(x) for x in recipient_ids]
            placeholders = ", ".join(["%s"] * len(clean_ids))
            where.append(f"dj.recipient_id IN ({placeholders})")
            params.extend(clean_ids)

        cur.execute(
            f"""
            SELECT dj.id, dj.recipient_id, dj.attempts, dj.max_attempts, dj.is_permanent_error,
                   p.consent_status, p.deleted_at
            FROM dispatch_jobs dj
            JOIN patients p ON dj.patient_id = p.id
            WHERE {' AND '.join(where)}
            """,
            tuple(params),
        )
        rows = cur.fetchall()

        for row in rows:
            if row["is_permanent_error"]:
                skipped_permanent += 1
                continue
            if row["deleted_at"] is not None:
                skipped_archived += 1
                continue
            if row["consent_status"] != "opted_in":
                skipped_unsubscribed += 1
                cur.execute(
                    """
                    UPDATE dispatch_jobs SET status = 'skipped', error_message = 'Patient unsubscribed; retry skipped'
                    WHERE id = %s
                    """,
                    (row["id"],),
                )
                cur.execute(
                    """
                    UPDATE campaign_recipients
                    SET delivery_status = 'skipped_opt_out', error_message = 'Patient unsubscribed; retry skipped',
                        exclusion_reason = 'Unsubscribed before retry'
                    WHERE id = %s
                    """,
                    (row["recipient_id"],),
                )
                continue

            new_max = max(int(row["max_attempts"] or 1), int(row["attempts"] or 0) + extra)
            cur.execute(
                """
                UPDATE dispatch_jobs
                SET status = 'queued',
                    claim_token = NULL,
                    locked_at = NULL,
                    max_attempts = %s,
                    next_attempt_at = UTC_TIMESTAMP()
                WHERE id = %s AND status = 'failed'
                """,
                (new_max, row["id"]),
            )
            if cur.rowcount == 1:
                retried += 1
                cur.execute(
                    "UPDATE campaign_recipients SET delivery_status = 'queued' WHERE id = %s AND delivery_status = 'failed'",
                    (row["recipient_id"],),
                )

        if retried > 0:
            cur.execute(
                """
                UPDATE campaigns
                SET status = 'approved', completed_at = NULL, claim_token = NULL, claimed_at = NULL
                WHERE id = %s AND hospital_id = %s
                """,
                (campaign_id, hospital_id),
            )
        refresh_campaign_queue_counters(cur, campaign_id)

    return {
        "retried_count": retried,
        "skipped_unsubscribed_count": skipped_unsubscribed,
        "skipped_permanent_count": skipped_permanent,
        "skipped_archived_count": skipped_archived,
    }


def process_dispatch_queue(batch_size=20, hospital_id=None, campaign_id=None, backoff_base_seconds=30):
    """Recover stale jobs, atomically claim due jobs, and process them."""
    recovered = recover_stale_processing_jobs()
    jobs = claim_next_jobs(batch_size=batch_size, hospital_id=hospital_id, campaign_id=campaign_id)
    summary = {
        "recovered": recovered,
        "processed": 0,
        "sent": 0,
        "simulated": 0,
        "failed": 0,
        "uncertain": 0,
        "retried": 0,
        "skipped": 0,
        "cancelled": 0,
        "paused": 0,
    }
    for job in jobs:
        outcome = process_claimed_job(job, backoff_base_seconds=backoff_base_seconds)
        summary["processed"] += 1
        summary[outcome] = summary.get(outcome, 0) + 1
    return summary
