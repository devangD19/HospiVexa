"""Migration 002: Phase 1 security, consent safety, audit logs, and dispatch reliability.

Strictly additive and non-destructive. Safe to run on an existing hospital_campaign database.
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


def _index_exists(cur, table, index_name):
    cur.execute(
        """
        SELECT 1 FROM INFORMATION_SCHEMA.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND INDEX_NAME = %s
        LIMIT 1
        """,
        (table, index_name),
    )
    return cur.fetchone() is not None


def _fk_delete_rule(cur, table, constraint_name):
    cur.execute(
        """
        SELECT DELETE_RULE FROM INFORMATION_SCHEMA.REFERENTIAL_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME = %s AND CONSTRAINT_NAME = %s
        LIMIT 1
        """,
        (table, constraint_name),
    )
    row = cur.fetchone()
    if not row:
        return None
    return row["DELETE_RULE"] if isinstance(row, dict) else row[0]


def upgrade(cur):
    """Apply Phase 1 additive schema changes."""
    # 1. Default new patient consent to 'pending' (never alters existing rows)
    cur.execute(
        """
        ALTER TABLE patients
        MODIFY COLUMN consent_status ENUM('opted_in', 'opted_out', 'pending') NOT NULL DEFAULT 'pending'
        """
    )

    # 2. Soft-delete columns on patients so consent audit history is preserved
    if not _column_exists(cur, "patients", "deleted_at"):
        cur.execute("ALTER TABLE patients ADD COLUMN deleted_at DATETIME NULL DEFAULT NULL AFTER notes")
    if not _column_exists(cur, "patients", "deleted_by"):
        cur.execute("ALTER TABLE patients ADD COLUMN deleted_by INT NULL DEFAULT NULL AFTER deleted_at")
    if not _index_exists(cur, "patients", "idx_patients_deleted_at"):
        cur.execute("ALTER TABLE patients ADD INDEX idx_patients_deleted_at (deleted_at)")
    if _fk_delete_rule(cur, "patients", "fk_patients_deleted_by") is None:
        cur.execute(
            """
            ALTER TABLE patients
            ADD CONSTRAINT fk_patients_deleted_by
                FOREIGN KEY (deleted_by) REFERENCES admins(id)
                ON DELETE SET NULL
            """
        )

    # 3. Protect consent_audit_logs from accidental cascade deletion
    fk_rule = _fk_delete_rule(cur, "consent_audit_logs", "fk_consent_patient")
    if fk_rule and fk_rule.upper() != "RESTRICT":
        cur.execute("ALTER TABLE consent_audit_logs DROP FOREIGN KEY fk_consent_patient")
        cur.execute(
            """
            ALTER TABLE consent_audit_logs
            ADD CONSTRAINT fk_consent_patient
                FOREIGN KEY (patient_id) REFERENCES patients(id)
                ON DELETE RESTRICT
            """
        )

    # 4. Separate header & body variable counts on whatsapp_templates
    if not _column_exists(cur, "whatsapp_templates", "header_variable_count"):
        cur.execute(
            "ALTER TABLE whatsapp_templates ADD COLUMN header_variable_count INT NOT NULL DEFAULT 0 AFTER variable_count"
        )
    if not _column_exists(cur, "whatsapp_templates", "body_variable_count"):
        cur.execute(
            "ALTER TABLE whatsapp_templates ADD COLUMN body_variable_count INT NOT NULL DEFAULT 0 AFTER header_variable_count"
        )

    # 5. Atomic dispatch claim lock & composite schedule index on campaigns
    if not _column_exists(cur, "campaigns", "claim_token"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN claim_token VARCHAR(64) NULL DEFAULT NULL AFTER status")
    if not _column_exists(cur, "campaigns", "claimed_at"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN claimed_at DATETIME NULL DEFAULT NULL AFTER claim_token")
    if not _index_exists(cur, "campaigns", "idx_campaigns_status_scheduled_at"):
        cur.execute(
            "ALTER TABLE campaigns ADD INDEX idx_campaigns_status_scheduled_at (status, scheduled_at)"
        )

    # 6. Retry tracking on campaign_recipients
    if not _column_exists(cur, "campaign_recipients", "retry_count"):
        cur.execute(
            "ALTER TABLE campaign_recipients ADD COLUMN retry_count INT NOT NULL DEFAULT 0 AFTER error_message"
        )
    if not _column_exists(cur, "campaign_recipients", "last_attempt_at"):
        cur.execute(
            "ALTER TABLE campaign_recipients ADD COLUMN last_attempt_at DATETIME NULL DEFAULT NULL AFTER retry_count"
        )

    # 7. Composite patient timeline index on message_logs
    if not _index_exists(cur, "message_logs", "idx_msg_logs_patient_created_at"):
        cur.execute(
            "ALTER TABLE message_logs ADD INDEX idx_msg_logs_patient_created_at (patient_id, created_at)"
        )

    # 8. Admin security audit logs
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS admin_audit_logs (
            id INT AUTO_INCREMENT PRIMARY KEY,
            admin_id INT NULL,
            action VARCHAR(80) NOT NULL,
            resource_type VARCHAR(60) NULL,
            resource_id VARCHAR(64) NULL,
            details_json JSON NULL,
            ip_address VARCHAR(64) NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_admin_audit_admin (admin_id),
            INDEX idx_admin_audit_action (action),
            INDEX idx_admin_audit_created_at (created_at),
            CONSTRAINT fk_admin_audit_admin
                FOREIGN KEY (admin_id) REFERENCES admins(id)
                ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    # 9. Revoked JWT tokens (logout & token invalidation)
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS revoked_tokens (
            jti VARCHAR(64) PRIMARY KEY,
            admin_id INT NULL,
            expires_at DATETIME NOT NULL,
            revoked_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_revoked_tokens_expires (expires_at),
            CONSTRAINT fk_revoked_tokens_admin
                FOREIGN KEY (admin_id) REFERENCES admins(id)
                ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )
