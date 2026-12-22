"""Migration 008: Self-service hospital activation (remove mandatory Platform Admin approval gate).

Strictly additive and non-destructive:
- Extends hospitals.verification_status ENUM with 'active'.
- Adds onboarding_completed_at column on hospitals.
- Safely activates existing non-suspended, non-rejected pending hospitals.
- Preserves all existing records, documents, and safety suspension states.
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
        ALTER TABLE hospitals
        MODIFY COLUMN verification_status ENUM(
            'active',
            'pending',
            'under_review',
            'additional_info_required',
            'verified',
            'rejected',
            'suspended'
        ) NOT NULL DEFAULT 'active'
        """
    )

    if not _column_exists(cur, "hospitals", "onboarding_completed_at"):
        cur.execute(
            "ALTER TABLE hospitals ADD COLUMN onboarding_completed_at DATETIME NULL DEFAULT NULL AFTER reviewed_at"
        )

    # Activate existing eligible hospitals that were stuck waiting for manual approval.
    # Never alter 'suspended', 'rejected', or inactive hospitals.
    cur.execute(
        """
        SELECT id, verification_status
        FROM hospitals
        WHERE is_active = TRUE
          AND verification_status IN ('pending', 'under_review', 'additional_info_required')
        """
    )
    rows = cur.fetchall()
    for row in rows:
        hid = row["id"] if isinstance(row, dict) else row[0]
        prev = row["verification_status"] if isinstance(row, dict) else row[1]
        cur.execute(
            """
            UPDATE hospitals
            SET verification_status = 'active',
                onboarding_completed_at = COALESCE(onboarding_completed_at, UTC_TIMESTAMP())
            WHERE id = %s
            """,
            (hid,),
        )
        cur.execute(
            """
            INSERT INTO hospital_verifications (hospital_id, previous_status, new_status, reason, changed_by)
            VALUES (%s, %s, 'active', 'Self-service activation enabled (no manual Platform Admin approval required).', NULL)
            """,
            (hid, prev),
        )


def downgrade(cur):
    """Revert default status without deleting any hospital records."""
    cur.execute(
        """
        UPDATE hospitals
        SET verification_status = 'verified'
        WHERE verification_status = 'active'
        """
    )
    cur.execute(
        """
        ALTER TABLE hospitals
        MODIFY COLUMN verification_status ENUM(
            'pending',
            'under_review',
            'additional_info_required',
            'verified',
            'rejected',
            'suspended'
        ) NOT NULL DEFAULT 'pending'
        """
    )
