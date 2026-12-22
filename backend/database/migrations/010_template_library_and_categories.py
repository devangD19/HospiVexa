"""Migration 010: Phase 5 — central platform_template_library & extended hospital template metadata.

Strictly additive and idempotent. Preserves all existing templates and campaign FK relationships.
"""

STARTER_LIBRARY_TEMPLATES = [
    (
        "appointment_reminder_general",
        "Appointment Reminders",
        "UTILITY",
        "en",
        "Appointment Reminder",
        "Hello {{1}}, this is a reminder regarding your upcoming visit with {{2}} at our hospital. Please reach 15 minutes early.",
        "Reply STOP to opt out.",
        1,
    ),
    (
        "followup_visit_reminder",
        "Follow-up Messages",
        "UTILITY",
        "en",
        "Follow-up Reminder",
        "Hello {{1}}, we hope you are doing well. This is a friendly reminder to schedule your follow-up consultation with {{2}}.",
        "Reply STOP to opt out.",
        1,
    ),
    (
        "preventive_checkup_awareness",
        "Preventive Healthcare",
        "MARKETING",
        "en",
        "Preventive Health Checkup",
        "Hello {{1}}, regular preventive screenings help catch issues early. Call our helpdesk to learn more about {{2}} packages.",
        "Reply STOP to opt out.",
        1,
    ),
    (
        "seasonal_health_camp",
        "Seasonal Campaigns",
        "MARKETING",
        "en",
        "Community Health Camp",
        "Hello {{1}}, we are hosting a {{2}} health awareness camp this weekend. Contact our reception desk for timings.",
        "Reply STOP to opt out.",
        1,
    ),
    (
        "hospital_announcement_update",
        "Hospital Announcements",
        "UTILITY",
        "en",
        "Hospital Update",
        "Hello {{1}}, please note an important update regarding {{2}}. Contact our hospital reception for assistance.",
        "Thank you for trusting our care.",
        1,
    ),
    (
        "health_awareness_tips",
        "Health Awareness",
        "MARKETING",
        "en",
        "Wellness Update",
        "Hello {{1}}, stay hydrated and prioritize routine checkups this season. Our {{2}} team is here to support your family.",
        "Reply STOP to opt out.",
        1,
    ),
]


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
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_template_library (
            id INT AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(150) NOT NULL,
            use_case_category VARCHAR(80) NOT NULL DEFAULT 'General Hospital Updates',
            meta_category ENUM('UTILITY', 'MARKETING', 'AUTHENTICATION') NOT NULL DEFAULT 'UTILITY',
            language_code VARCHAR(20) NOT NULL DEFAULT 'en',
            header_text VARCHAR(255) NULL,
            body_text TEXT NOT NULL,
            footer_text VARCHAR(120) NULL,
            buttons_json JSON NULL,
            variable_count INT NOT NULL DEFAULT 0,
            header_variable_count INT NOT NULL DEFAULT 0,
            body_variable_count INT NOT NULL DEFAULT 0,
            is_published BOOLEAN NOT NULL DEFAULT FALSE,
            is_archived BOOLEAN NOT NULL DEFAULT FALSE,
            created_by INT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY uq_platform_tpl_name_lang (name, language_code),
            INDEX idx_platform_tpl_published (is_published, is_archived),
            INDEX idx_platform_tpl_category (use_case_category),
            CONSTRAINT fk_platform_tpl_created_by
                FOREIGN KEY (created_by) REFERENCES admins(id)
                ON DELETE SET NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )

    cur.execute(
        """
        ALTER TABLE whatsapp_templates
        MODIFY COLUMN approval_status ENUM(
            'DRAFT',
            'PENDING',
            'SUBMITTED',
            'APPROVED',
            'REJECTED',
            'PAUSED',
            'DISABLED'
        ) NOT NULL DEFAULT 'DRAFT'
        """
    )

    if not _column_exists(cur, "whatsapp_templates", "use_case_category"):
        cur.execute(
            """
            ALTER TABLE whatsapp_templates
            ADD COLUMN use_case_category VARCHAR(80) NOT NULL DEFAULT 'General Hospital Updates'
            AFTER category
            """
        )

    if not _column_exists(cur, "whatsapp_templates", "buttons_json"):
        cur.execute(
            "ALTER TABLE whatsapp_templates ADD COLUMN buttons_json JSON NULL AFTER footer_text"
        )

    if not _column_exists(cur, "whatsapp_templates", "source_platform_template_id"):
        cur.execute(
            "ALTER TABLE whatsapp_templates ADD COLUMN source_platform_template_id INT NULL AFTER meta_template_id"
        )

    if not _column_exists(cur, "whatsapp_templates", "template_origin"):
        cur.execute(
            """
            ALTER TABLE whatsapp_templates
            ADD COLUMN template_origin ENUM('local', 'platform_copy', 'meta_synced') NOT NULL DEFAULT 'local'
            AFTER source_platform_template_id
            """
        )

    if not _column_exists(cur, "whatsapp_templates", "is_archived"):
        cur.execute(
            "ALTER TABLE whatsapp_templates ADD COLUMN is_archived BOOLEAN NOT NULL DEFAULT FALSE AFTER approval_status"
        )

    if not _fk_exists(cur, "whatsapp_templates", "fk_tpl_source_platform"):
        cur.execute(
            """
            ALTER TABLE whatsapp_templates
            ADD CONSTRAINT fk_tpl_source_platform
                FOREIGN KEY (source_platform_template_id) REFERENCES platform_template_library(id)
                ON DELETE SET NULL
            """
        )

    # Seed generic published starter templates idempotently
    for name, use_case, meta_cat, lang, header, body, footer, published in STARTER_LIBRARY_TEMPLATES:
        cur.execute(
            """
            INSERT INTO platform_template_library (
                name, use_case_category, meta_category, language_code,
                header_text, body_text, footer_text,
                variable_count, header_variable_count, body_variable_count,
                is_published, is_archived
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, 2, 0, 2, %s, FALSE)
            ON DUPLICATE KEY UPDATE id = id
            """,
            (name, use_case, meta_cat, lang, header, body, footer, published),
        )


def downgrade(cur):
    if _fk_exists(cur, "whatsapp_templates", "fk_tpl_source_platform"):
        cur.execute("ALTER TABLE whatsapp_templates DROP FOREIGN KEY fk_tpl_source_platform")
    for col in ("is_archived", "template_origin", "source_platform_template_id", "buttons_json", "use_case_category"):
        if _column_exists(cur, "whatsapp_templates", col):
            cur.execute(f"ALTER TABLE whatsapp_templates DROP COLUMN {col}")
    cur.execute("DROP TABLE IF EXISTS platform_template_library")
