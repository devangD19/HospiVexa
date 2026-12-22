"""Migration 007: Add password_reset_otps table for 3-step OTP password recovery.

Strictly additive and idempotent. Does not alter or drop any existing table or record.
"""


def upgrade(cur):
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS password_reset_otps (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            otp_hash VARCHAR(128) NOT NULL,
            attempts INT NOT NULL DEFAULT 0,
            max_attempts INT NOT NULL DEFAULT 5,
            resend_available_at DATETIME NOT NULL,
            expires_at DATETIME NOT NULL,
            verified_at DATETIME NULL DEFAULT NULL,
            reset_token_hash VARCHAR(64) NULL DEFAULT NULL,
            used_at DATETIME NULL DEFAULT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_pw_otp_user_created (user_id, created_at),
            INDEX idx_pw_otp_expires (expires_at),
            UNIQUE KEY uq_pw_otp_reset_token_hash (reset_token_hash),
            CONSTRAINT fk_pw_otp_user
                FOREIGN KEY (user_id) REFERENCES admins(id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )


def downgrade(cur):
    """Reverse migration 007 cleanly."""
    cur.execute("DROP TABLE IF EXISTS password_reset_otps")
