"""Standalone durable MySQL dispatch worker process for Hospivexa.

Usage (from backend/):
    .\\venv\\Scripts\\python.exe worker.py

For DEMO mode:
    $env:ENV_FILE=".env.demo"
    .\\venv\\Scripts\\python.exe worker.py

Safe to run alongside the Flask web app — uses atomic MySQL FOR UPDATE SKIP LOCKED
claiming, stale-lock recovery, and graceful SIGINT/SIGTERM shutdown.
"""

import logging
import os
import signal
import threading

from app import create_app
from config.settings import Config
from services.dispatch_queue_service import process_dispatch_queue
from services.scheduler_service import run_due_scheduled_campaigns

logging.basicConfig(
    level=getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("hospivexa.worker")

_stop_event = threading.Event()


def _handle_shutdown(signum, _frame):
    logger.info("Received signal %s; shutting down worker gracefully after current tick.", signum)
    _stop_event.set()


def run_worker(poll_interval_seconds=None, batch_size=50):
    if poll_interval_seconds is None:
        poll_interval_seconds = max(2, int(os.getenv("WORKER_POLL_INTERVAL_SECONDS", "10")))

    signal.signal(signal.SIGINT, _handle_shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_shutdown)

    app = create_app(start_scheduler=False)
    logger.info(
        "Hospivexa dispatch worker started (env=%s, db=%s, simulated_whatsapp=%s, poll=%ss).",
        Config.get_app_env(app.config),
        app.config.get("DB_NAME"),
        Config.is_simulated_whatsapp(app.config),
        poll_interval_seconds,
    )

    while not _stop_event.is_set():
        try:
            with app.app_context():
                sched = run_due_scheduled_campaigns()
                queue = process_dispatch_queue(batch_size=batch_size)
                if sched["processed_count"] or queue["processed"] or queue["recovered"]:
                    logger.info("Tick summary: scheduled=%s queue=%s", sched, queue)
        except Exception as exc:
            logger.exception("Worker loop error: %s", exc)
        _stop_event.wait(timeout=poll_interval_seconds)

    logger.info("Hospivexa dispatch worker exited cleanly.")


if __name__ == "__main__":
    run_worker()
