"""Secure SHA-256 hashed, expiring, single-use tokens for email verification and password reset."""

from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from config.settings import Config
from database.db import db_cursor


def _hash_token(raw_token):
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _utc_now_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def create_email_verification_token(user_id, ttl_hours=None, cursor=None):
    """Invalidate older unused tokens and store a new hashed email verification token."""
    hours = int(Config.EMAIL_VERIFICATION_TTL_HOURS if ttl_hours is None else ttl_hours)
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    expires_at = _utc_now_naive() + timedelta(hours=hours)

    def _run(cur):
        cur.execute(
            "UPDATE email_verification_tokens SET used_at = UTC_TIMESTAMP() WHERE user_id = %s AND used_at IS NULL",
            (user_id,),
        )
        cur.execute(
            """
            INSERT INTO email_verification_tokens (user_id, token_hash, expires_at)
            VALUES (%s, %s, %s)
            """,
            (user_id, token_hash, expires_at),
        )

    if cursor is not None:
        _run(cursor)
    else:
        with db_cursor(commit=True) as cur:
            _run(cur)
    return raw_token, expires_at


def consume_email_verification_token(raw_token):
    """Validate and consume a single-use email verification token. Returns user_id or None."""
    if not raw_token or not isinstance(raw_token, str):
        return None
    token_hash = _hash_token(raw_token.strip())
    now = _utc_now_naive()

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT id, user_id, expires_at, used_at
            FROM email_verification_tokens
            WHERE token_hash = %s
            LIMIT 1
            """,
            (token_hash,),
        )
        row = cur.fetchone()
        if not row or row["used_at"] is not None or row["expires_at"] < now:
            return None

        cur.execute(
            "UPDATE email_verification_tokens SET used_at = UTC_TIMESTAMP() WHERE id = %s AND used_at IS NULL",
            (row["id"],),
        )
        if cur.rowcount != 1:
            return None

        cur.execute(
            "UPDATE admins SET email_verified = TRUE, email_verified_at = UTC_TIMESTAMP() WHERE id = %s",
            (row["user_id"],),
        )
        return row["user_id"]


def create_password_reset_token(user_id, ttl_minutes=None):
    """Invalidate older unused tokens and store a new hashed password reset token."""
    minutes = int(Config.PASSWORD_RESET_TTL_MINUTES if ttl_minutes is None else ttl_minutes)
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    expires_at = _utc_now_naive() + timedelta(minutes=minutes)

    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE password_reset_tokens SET used_at = UTC_TIMESTAMP() WHERE user_id = %s AND used_at IS NULL",
            (user_id,),
        )
        cur.execute(
            """
            INSERT INTO password_reset_tokens (user_id, token_hash, expires_at)
            VALUES (%s, %s, %s)
            """,
            (user_id, token_hash, expires_at),
        )
    return raw_token, expires_at


def consume_password_reset_token(raw_token, new_password_hash):
    """Consume a valid single-use reset token, update password, and revoke all existing sessions."""
    if not raw_token or not isinstance(raw_token, str):
        return None
    token_hash = _hash_token(raw_token.strip())
    now = _utc_now_naive()

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT id, user_id, expires_at, used_at
            FROM password_reset_tokens
            WHERE token_hash = %s
            LIMIT 1
            """,
            (token_hash,),
        )
        row = cur.fetchone()
        if not row or row["used_at"] is not None or row["expires_at"] < now:
            return None

        cur.execute(
            "UPDATE password_reset_tokens SET used_at = UTC_TIMESTAMP() WHERE id = %s AND used_at IS NULL",
            (row["id"],),
        )
        if cur.rowcount != 1:
            return None

        cur.execute(
            """
            UPDATE admins
            SET password_hash = %s,
                token_version = token_version + 1,
                password_changed_at = UTC_TIMESTAMP()
            WHERE id = %s
            """,
            (new_password_hash, row["user_id"]),
        )
        return row["user_id"]
