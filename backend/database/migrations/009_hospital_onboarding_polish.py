"""Migration 009: Phase 2 — optional document applicability flag & document updated_at timestamp.

Strictly additive and idempotent. Does not drop tables, delete records, or reset statuses.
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
    if not _column_exists(cur, "hospital_profiles", "documents_not_applicable"):
        cur.execute(
            """
            ALTER TABLE hospital_profiles
            ADD COLUMN documents_not_applicable BOOLEAN NOT NULL DEFAULT FALSE
            AFTER representative_authorized
            """
        )

    if not _column_exists(cur, "hospital_documents", "updated_at"):
        cur.execute(
            """
            ALTER TABLE hospital_documents
            ADD COLUMN updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            ON UPDATE CURRENT_TIMESTAMP
            AFTER created_at
            """
        )


def downgrade(cur):
    if _column_exists(cur, "hospital_profiles", "documents_not_applicable"):
        cur.execute("ALTER TABLE hospital_profiles DROP COLUMN documents_not_applicable")
    if _column_exists(cur, "hospital_documents", "updated_at"):
        cur.execute("ALTER TABLE hospital_documents DROP COLUMN updated_at")
