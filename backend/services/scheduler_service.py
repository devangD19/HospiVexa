import logging
import os
import threading
import time

from database.db import db_cursor
from services.campaign_service import dispatch_campaign
from services.dispatch_queue_service import process_dispatch_queue
from services.errors import APIError

logger = logging.getLogger(__name__)
_scheduler_started = False
_scheduler_lock = threading.Lock()


def run_due_scheduled_campaigns(hospital_id=None):
    """Find due scheduled campaigns (optionally scoped to hospital_id) and dispatch them."""
    with db_cursor() as cur:
        if hospital_id is not None:
            cur.execute(
                """
                SELECT id, hospital_id
                FROM campaigns
                WHERE hospital_id = %s
                  AND status = 'scheduled'
                  AND claim_token IS NULL
                  AND scheduled_at IS NOT NULL
                  AND scheduled_at <= UTC_TIMESTAMP()
                ORDER BY scheduled_at ASC
                """,
                (hospital_id,),
            )
        else:
            cur.execute(
                """
                SELECT id, hospital_id
                FROM campaigns
                WHERE status = 'scheduled'
                  AND claim_token IS NULL
                  AND scheduled_at IS NOT NULL
                  AND scheduled_at <= UTC_TIMESTAMP()
                ORDER BY scheduled_at ASC
                """
            )
        due_rows = cur.fetchall()

    processed_ids = []
    skipped_ids = []
    for row in due_rows:
        campaign_id = row["id"]
        row_hospital_id = row["hospital_id"]
        try:
            dispatch_campaign(row_hospital_id, campaign_id)
            processed_ids.append(campaign_id)
        except APIError as exc:
            if exc.status_code == 409:
                skipped_ids.append(campaign_id)
                logger.info("Scheduled campaign %s already claimed by another worker.", campaign_id)
            else:
                logger.warning("Scheduled campaign %s rejected: %s", campaign_id, exc.message)
        except Exception as exc:
            logger.exception("Failed to dispatch scheduled campaign %s: %s", campaign_id, exc)

    return {
        "processed_count": len(processed_ids),
        "campaign_ids": processed_ids,
        "skipped_campaign_ids": skipped_ids,
    }


def start_background_scheduler(app, interval_seconds=30):
    """Start a single daemon thread that checks for due scheduled campaigns."""
    global _scheduler_started

    if app.config.get("TESTING"):
        return

    # Avoid starting twice when Flask debug reloader spawns parent + child processes
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return

    with _scheduler_lock:
        if _scheduler_started:
            return
        _scheduler_started = True

    def _loop():
        while True:
            try:
                with app.app_context():
                    run_due_scheduled_campaigns()
                    process_dispatch_queue(batch_size=25)
            except Exception as exc:
                logger.warning("Scheduler loop error: %s", exc)
            time.sleep(interval_seconds)

    thread = threading.Thread(target=_loop, name="campaign-scheduler", daemon=True)
    thread.start()
