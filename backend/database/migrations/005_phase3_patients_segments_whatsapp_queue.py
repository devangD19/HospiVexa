"""Migration 005: Phase 3 — extended patient fields, normalized tags, reusable segments,
per-hospital encrypted WhatsApp configs, campaign approval workflow, and MySQL dispatch queue.

Strictly additive and non-destructive.
"""

import re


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


def _fk_exists(cur, table, constraint_name):
    cur.execute(
        """
        SELECT 1 FROM INFORMATION_SCHEMA.REFERENTIAL_CONSTRAINTS
        WHERE CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME = %s AND CONSTRAINT_NAME = %s
        LIMIT 1
        """,
        (table, constraint_name),
    )
    return cur.fetchone() is not None


def upgrade(cur):
    # 1. Administrative patient profile fields (strictly non-medical)
    if not _column_exists(cur, "patients", "email"):
        cur.execute("ALTER TABLE patients ADD COLUMN email VARCHAR(190) NULL DEFAULT NULL AFTER phone_number")
    if not _column_exists(cur, "patients", "date_of_birth"):
        cur.execute("ALTER TABLE patients ADD COLUMN date_of_birth DATE NULL DEFAULT NULL AFTER email")
    if not _column_exists(cur, "patients", "age"):
        cur.execute("ALTER TABLE patients ADD COLUMN age SMALLINT UNSIGNED NULL DEFAULT NULL AFTER date_of_birth")
    if not _column_exists(cur, "patients", "gender"):
        cur.execute(
            "ALTER TABLE patients ADD COLUMN gender ENUM('female', 'male', 'other', 'prefer_not_to_say') NULL DEFAULT NULL AFTER age"
        )
    if not _column_exists(cur, "patients", "category"):
        cur.execute("ALTER TABLE patients ADD COLUMN category VARCHAR(80) NULL DEFAULT NULL AFTER department")
    if not _index_exists(cur, "patients", "idx_patients_hospital_created"):
        cur.execute("ALTER TABLE patients ADD INDEX idx_patients_hospital_created (hospital_id, created_at)")
    if not _index_exists(cur, "patients", "idx_patients_hospital_gender"):
        cur.execute("ALTER TABLE patients ADD INDEX idx_patients_hospital_gender (hospital_id, gender)")

    # 2. Normalized per-hospital patient tags
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS patient_tags (
            id INT AUTO_INCREMENT PRIMARY KEY,
            hospital_id INT NOT NULL,
            patient_id INT NOT NULL,
            tag VARCHAR(60) NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_patient_tag (hospital_id, patient_id, tag),
            INDEX idx_ptags_hospital_tag (hospital_id, tag),
            CONSTRAINT fk_ptags_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_ptags_patient
                FOREIGN KEY (patient_id) REFERENCES patients(id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    # Backfill existing delimited tags cleanly
    cur.execute("SELECT id, hospital_id, tags FROM patients WHERE tags IS NOT NULL AND tags != ''")
    for row in cur.fetchall():
        pid = row["id"] if isinstance(row, dict) else row[0]
        hid = row["hospital_id"] if isinstance(row, dict) else row[1]
        raw_tags = row["tags"] if isinstance(row, dict) else row[2]
        for token in re.split(r"[;,]+", raw_tags or ""):
            clean = token.strip().lower()[:60]
            if clean:
                cur.execute(
                    """
                    INSERT INTO patient_tags (hospital_id, patient_id, tag)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE id = id
                    """,
                    (hid, pid, clean),
                )

    # 3. Reusable hospital-scoped patient segments
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS patient_segments (
            id INT AUTO_INCREMENT PRIMARY KEY,
            hospital_id INT NOT NULL,
            name VARCHAR(120) NOT NULL,
            description VARCHAR(400) NULL,
            filter_rules_json JSON NOT NULL,
            cached_count INT NOT NULL DEFAULT 0,
            created_by INT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY uq_segment_hospital_name (hospital_id, name),
            INDEX idx_segments_hospital (hospital_id),
            CONSTRAINT fk_segments_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_segments_created_by
                FOREIGN KEY (created_by) REFERENCES admins(id)
                ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    # 4. Per-hospital encrypted WhatsApp Business Cloud API configuration
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS hospital_whatsapp_configs (
            id INT AUTO_INCREMENT PRIMARY KEY,
            hospital_id INT NOT NULL,
            api_version VARCHAR(20) NOT NULL DEFAULT 'v21.0',
            waba_id VARCHAR(100) NULL,
            phone_number_id VARCHAR(100) NULL,
            access_token_encrypted TEXT NULL,
            app_secret_encrypted TEXT NULL,
            webhook_verify_token_encrypted TEXT NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            last_validated_at DATETIME NULL,
            last_validation_status VARCHAR(40) NULL,
            last_validation_message VARCHAR(500) NULL,
            updated_by INT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY uq_hwa_hospital (hospital_id),
            UNIQUE KEY uq_hwa_phone_number_id (phone_number_id),
            CONSTRAINT fk_hwa_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_hwa_updated_by
                FOREIGN KEY (updated_by) REFERENCES admins(id)
                ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    # 5. Campaign approval workflow, segment linkage & queue counters
    cur.execute(
        """
        ALTER TABLE campaigns
        MODIFY COLUMN status ENUM(
            'draft',
            'pending_approval',
            'approved',
            'scheduled',
            'running',
            'completed',
            'paused',
            'cancelled',
            'failed'
        ) NOT NULL DEFAULT 'draft'
        """
    )
    if not _column_exists(cur, "campaigns", "segment_id"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN segment_id INT NULL DEFAULT NULL AFTER target_tag")
    if not _fk_exists(cur, "campaigns", "fk_campaigns_segment"):
        cur.execute(
            """
            ALTER TABLE campaigns
            ADD CONSTRAINT fk_campaigns_segment
                FOREIGN KEY (segment_id) REFERENCES patient_segments(id)
                ON DELETE SET NULL
            """
        )
    if not _column_exists(cur, "campaigns", "approved_by"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN approved_by INT NULL DEFAULT NULL AFTER created_by")
    if not _column_exists(cur, "campaigns", "approved_at"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN approved_at DATETIME NULL DEFAULT NULL AFTER approved_by")
    if not _fk_exists(cur, "campaigns", "fk_campaigns_approved_by"):
        cur.execute(
            """
            ALTER TABLE campaigns
            ADD CONSTRAINT fk_campaigns_approved_by
                FOREIGN KEY (approved_by) REFERENCES admins(id)
                ON DELETE SET NULL
            """
        )
    if not _column_exists(cur, "campaigns", "queued_count"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN queued_count INT NOT NULL DEFAULT 0 AFTER total_recipients")
    if not _column_exists(cur, "campaigns", "skipped_count"):
        cur.execute("ALTER TABLE campaigns ADD COLUMN skipped_count INT NOT NULL DEFAULT 0 AFTER failed_count")

    # 6. Durable MySQL-backed message dispatch queue
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS dispatch_jobs (
            id INT AUTO_INCREMENT PRIMARY KEY,
            hospital_id INT NOT NULL,
            campaign_id INT NOT NULL,
            recipient_id INT NOT NULL,
            patient_id INT NOT NULL,
            status ENUM('queued', 'processing', 'sent', 'failed', 'skipped') NOT NULL DEFAULT 'queued',
            attempts INT NOT NULL DEFAULT 0,
            max_attempts INT NOT NULL DEFAULT 3,
            next_attempt_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            claim_token VARCHAR(64) NULL DEFAULT NULL,
            locked_at DATETIME NULL DEFAULT NULL,
            whatsapp_message_id VARCHAR(190) NULL DEFAULT NULL,
            error_code VARCHAR(50) NULL DEFAULT NULL,
            error_message VARCHAR(500) NULL DEFAULT NULL,
            is_permanent_error BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY uq_dispatch_campaign_recipient (campaign_id, recipient_id),
            INDEX idx_dispatch_claim (status, next_attempt_at, locked_at),
            INDEX idx_dispatch_hospital_campaign (hospital_id, campaign_id),
            CONSTRAINT fk_dispatch_hospital
                FOREIGN KEY (hospital_id) REFERENCES hospitals(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_dispatch_campaign
                FOREIGN KEY (campaign_id) REFERENCES campaigns(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_dispatch_recipient
                FOREIGN KEY (recipient_id) REFERENCES campaign_recipients(id)
                ON DELETE CASCADE,
            CONSTRAINT fk_dispatch_patient
                FOREIGN KEY (patient_id) REFERENCES patients(id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )
