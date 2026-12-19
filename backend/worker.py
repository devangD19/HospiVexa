"""Standalone durable MySQL dispatch worker process for Hospivexa.

Usage (from backend/):
    .\\venv\\Scripts\\python.exe worker.py

Safe to run alongside the Flask web app — uses atomic MySQL FOR UPDATE SKIP LOCKED
claiming and stale-lock recovery so multiple workers will not double-send messages.
"""

import logging
import time

from app import create_app
from services.dispatch_queue_service import process_dispatch_queue
from services.scheduler_service import run_due_scheduled_campaigns

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("hospivexa.worker")


def run_worker(poll_interval_seconds=10):
    app = create_app(start_scheduler=False)
    logger.info("Hospivexa dispatch worker started (poll interval: %ss).", poll_interval_seconds)
    while True:
        try:
            with app.app_context():
                sched = run_due_scheduled_campaigns()
                queue = process_dispatch_queue(batch_size=50)
                if sched["processed_count"] or queue["processed"] or queue["recovered"]:
                    logger.info("Tick summary: scheduled=%s queue=%s", sched, queue)
        except KeyboardInterrupt:
            logger.info("Worker stopped by user.")
            break
        except Exception as exc:
            logger.exception("Worker loop error: %s", exc)
        time.sleep(poll_interval_seconds)


if __name__ == "__main__":
    run_worker()
