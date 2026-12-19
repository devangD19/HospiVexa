"""Migration 006: Phase 5 — explicit simulated dispatch tracking for demo mode.

Adds 'simulated' status to campaign_recipients.delivery_status and dispatch_jobs.status,
campaigns.simulated_count, and message_logs.is_simulated so simulated college-demo
dispatches are NEVER confused with genuinely sent or delivered Meta WhatsApp messages.

Strictly additive and non-destructive.
"""


def _column_exists(cur, table, column):
    cur.execute(
        """
        SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s
        LIMIT 1
        """,
        (table, column),
    )
    return cur.fetchone() is not None


def upgrade(cur):
    cur.execute(
        """
        ALTER TABLE campaign_recipients
        MODIFY COLUMN delivery_status ENUM(
            'pending',
            'queued',
            'sent',
            'delivered',
            'read',
            'failed',
            'skipped_opt_out',
            'simulated'
        ) NOT NULL DEFAULT 'pending'
        """
    )

    cur.execute(
        """
        ALTER TABLE dispatch_jobs
        MODIFY COLUMN status ENUM(
            'queued',
            'processing',
            'sent',
            'failed',
            'skipped',
            'simulated'
        ) NOT NULL DEFAULT 'queued'
        """
    )

    if not _column_exists(cur, "campaigns", "simulated_count"):
        cur.execute(
            "ALTER TABLE campaigns ADD COLUMN simulated_count INT NOT NULL DEFAULT 0 AFTER skipped_count"
        )

    if not _column_exists(cur, "message_logs", "is_simulated"):
        cur.execute(
            "ALTER TABLE message_logs ADD COLUMN is_simulated BOOLEAN NOT NULL DEFAULT FALSE AFTER status"
        )
