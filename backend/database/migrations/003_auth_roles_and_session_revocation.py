"""Migration 003: Add campaign_manager role and token_version / password_changed_at for session revocation.

Strictly additive and backward-compatible. Preserves all existing accounts and roles.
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
    # 1. Add campaign_manager role without altering existing super_admin/admin/staff rows
    cur.execute(
        """
        ALTER TABLE admins
        MODIFY COLUMN role ENUM('super_admin', 'admin', 'campaign_manager', 'staff')
        NOT NULL DEFAULT 'staff'
        """
    )

    # 2. Add token_version and password_changed_at for instant global session revocation
    if not _column_exists(cur, "admins", "token_version"):
        cur.execute(
            "ALTER TABLE admins ADD COLUMN token_version INT NOT NULL DEFAULT 1 AFTER is_active"
        )
    if not _column_exists(cur, "admins", "password_changed_at"):
        cur.execute(
            "ALTER TABLE admins ADD COLUMN password_changed_at DATETIME NULL DEFAULT NULL AFTER token_version"
        )
