"""Migration 011: Phase 6 — WhatsApp connection health metadata and idempotent webhook_events.

Strictly additive and reversible. Preserves all existing WhatsApp configurations and logs.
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
    if not _column_exists(cur, "hospital_whatsapp_configs", "connection_status"):
        cur.execute(
            """
            ALTER TABLE hospital_whatsapp_configs
            ADD COLUMN connection_status VARCHAR(40) NOT NULL DEFAULT 'verification_required'
            AFTER is_active
            """
        )
    if not _column_exists(cur, "hospital_whatsapp_configs", "last_success_at"):
        cur.execute(
            """
            ALTER TABLE hospital_whatsapp_configs
            ADD COLUMN last_success_at DATETIME NULL DEFAULT NULL
            AFTER last_validated_at
            """
        )
    if not _column_exists(cur, "hospital_whatsapp_configs", "last_webhook_at"):
        cur.execute(
            """
            ALTER TABLE hospital_whatsapp_configs
            ADD COLUMN last_webhook_at DATETIME NULL DEFAULT NULL
            AFTER last_success_at
            """
        )
    if not _column_exists(cur, "hospital_whatsapp_configs", "display_phone_number"):
        cur.execute(
            """
            ALTER TABLE hospital_whatsapp_configs
            ADD COLUMN display_phone_number VARCHAR(40) NULL DEFAULT NULL
            AFTER phone_number_id
            """
        )
    if not _column_exists(cur, "hospital_whatsapp_configs", "verified_name"):
        cur.execute(
            """
            ALTER TABLE hospital_whatsapp_configs
            ADD COLUMN verified_name VARCHAR(160) NULL DEFAULT NULL
            AFTER display_phone_number
            """
        )

    # Backfill normalized connection_status from historical validation results
    cur.execute(
        """
        UPDATE hospital_whatsapp_configs
        SET connection_status = CASE
            WHEN last_validation_status = 'valid' THEN 'connected'
            WHEN last_validation_status IN ('invalid', 'network_error') THEN 'connection_failed'
            WHEN last_validation_status = 'token_invalid' THEN 'token_invalid'
            ELSE 'verification_required'
        END,
        last_success_at = CASE
            WHEN last_validation_status = 'valid' AND last_success_at IS NULL THEN last_validated_at
            ELSE last_success_at
        END
        """
    )

    # Idempotency ledger for Meta webhook deliveries (prevents duplicate processing)
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS webhook_events (
            id INT AUTO_INCREMENT PRIMARY KEY,
            hospital_id INT NULL,
            event_key VARCHAR(128) NOT NULL,
            event_type VARCHAR(40) NOT NULL DEFAULT 'other',
            received_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_webhook_event_key (event_key),
            INDEX idx_webhook_events_hospital (hospital_id, received_at),
            CONSTRAINT fk_webhook_events_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )


def downgrade(cur):
    cur.execute("DROP TABLE IF EXISTS webhook_events")
    for col in (
        "verified_name",
        "display_phone_number",
        "last_webhook_at",
        "last_success_at",
        "connection_status",
    ):
        if _column_exists(cur, "hospital_whatsapp_configs", col):
            cur.execute(f"ALTER TABLE hospital_whatsapp_configs DROP COLUMN `{col}`")
