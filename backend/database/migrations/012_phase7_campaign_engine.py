"""Migration 012: Phase 7 — campaign categories, lifecycle timestamps, uncertain/cancelled queue states,
and campaign_events activity timeline.

Strictly additive and reversible. Preserves all existing campaigns, recipients, jobs, and logs.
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
    # 1. Extend campaigns metadata & lifecycle counters
    if not _column_exists(cur, "campaigns", "category"):
        cur.execute(
            "ALTER TABLE campaigns ADD COLUMN category VARCHAR(80) NOT NULL DEFAULT 'General Hospital Updates' AFTER description"
        )
    if not _column_exists(cur, "campaigns", "scheduled_timezone"):
        cur.execute(
            "ALTER TABLE campaigns ADD COLUMN scheduled_timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Kolkata' AFTER scheduled_at"
        )
    if not _column_exists(cur, "campaigns", "paused_at"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN paused_at DATETIME NULL DEFAULT NULL AFTER started_at")
    if not _column_exists(cur, "campaigns", "cancelled_at"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN cancelled_at DATETIME NULL DEFAULT NULL AFTER paused_at")
    if not _column_exists(cur, "campaigns", "archived_at"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN archived_at DATETIME NULL DEFAULT NULL AFTER completed_at")
    if not _column_exists(cur, "campaigns", "eligible_count"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN eligible_count INT NOT NULL DEFAULT 0 AFTER total_recipients")
    if not _column_exists(cur, "campaigns", "excluded_count"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN excluded_count INT NOT NULL DEFAULT 0 AFTER eligible_count")
    if not _column_exists(cur, "campaigns", "uncertain_count"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN uncertain_count INT NOT NULL DEFAULT 0 AFTER failed_count")
    if not _column_exists(cur, "campaigns", "cancelled_count"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN cancelled_count INT NOT NULL DEFAULT 0 AFTER skipped_count")

    # Backfill eligible_count / excluded_count safely for historical campaigns
    cur.execute(
        """
        UPDATE campaigns
        SET eligible_count = CASE WHEN eligible_count = 0 THEN total_recipients ELSE eligible_count END,
            excluded_count = CASE WHEN excluded_count = 0 THEN skipped_count ELSE excluded_count END
        """
    )

    # 2. Extend campaign_recipients statuses & exclusion_reason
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
            'skipped_invalid',
            'cancelled',
            'uncertain',
            'simulated'
        ) NOT NULL DEFAULT 'pending'
        """
    )
    if not _column_exists(cur, "campaign_recipients", "exclusion_reason"):
        cur.execute(
            "ALTER TABLE campaign_recipients ADD COLUMN exclusion_reason VARCHAR(160) NULL DEFAULT NULL AFTER error_message"
        )

    # 3. Extend dispatch_jobs statuses & ambiguous flag
    cur.execute(
        """
        ALTER TABLE dispatch_jobs
        MODIFY COLUMN status ENUM(
            'queued',
            'processing',
            'sent',
            'failed',
            'skipped',
            'cancelled',
            'uncertain',
            'simulated'
        ) NOT NULL DEFAULT 'queued'
        """
    )
    if not _column_exists(cur, "dispatch_jobs", "is_ambiguous"):
        cur.execute(
            "ALTER TABLE dispatch_jobs ADD COLUMN is_ambiguous BOOLEAN NOT NULL DEFAULT FALSE AFTER is_permanent_error"
        )

    # 4. Campaign lifecycle & activity timeline
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS campaign_events (
            id INT AUTO_INCREMENT PRIMARY KEY,
            hospital_id INT NOT NULL,
            campaign_id INT NOT NULL,
            actor_id INT NULL,
            event_type VARCHAR(50) NOT NULL,
            message VARCHAR(255) NOT NULL,
            metadata_json JSON NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_camp_events_lookup (hospital_id, campaign_id, id),
            CONSTRAINT fk_camp_events_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_camp_events_campaign
                FOREIGN KEY (campaign_id) REFERENCES campaigns(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_camp_events_actor
                FOREIGN KEY (actor_id) REFERENCES admins(id)
                ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )


def downgrade(cur):
    cur.execute("DROP TABLE IF EXISTS campaign_events")
    if _column_exists(cur, "dispatch_jobs", "is_ambiguous"):
        cur.execute("ALTER TABLE dispatch_jobs DROP COLUMN is_ambiguous")
    if _column_exists(cur, "campaign_recipients", "exclusion_reason"):
        cur.execute("ALTER TABLE campaign_recipients DROP COLUMN exclusion_reason")
    for col in (
        "cancelled_count",
        "uncertain_count",
        "excluded_count",
        "eligible_count",
        "archived_at",
        "cancelled_at",
        "paused_at",
        "scheduled_timezone",
        "category",
    ):
        if _column_exists(cur, "campaigns", col):
            cur.execute(f"ALTER TABLE campaigns DROP COLUMN `{col}`")
