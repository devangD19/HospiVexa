"""Secure hashed, expiring, single-use tokens and 6-digit OTPs for email verification and password reset."""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import re
import secrets
from flask import current_app, has_app_context
from config.settings import Config
from database.db import db_cursor

_OTP_REGEX = re.compile(r"^\d{6}$")
_OTP_PBKDF2_ITERATIONS = 20000
_OTP_RESET_SESSION_GRACE_MINUTES = 10


def _hash_token(raw_token):
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _hash_otp(user_id, raw_otp, salt_hex=None):
    salt = salt_hex or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        f"{int(user_id)}:{raw_otp}".encode("utf-8"),
        bytes.fromhex(salt),
        _OTP_PBKDF2_ITERATIONS,
    ).hex()
    return f"{salt}${digest}"


def _verify_otp_hash(user_id, raw_otp, stored_hash):
    if not stored_hash or "$" not in stored_hash:
        return False
    salt_hex, expected_digest = stored_hash.split("$", 1)
    try:
        salt_bytes = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    candidate_digest = hashlib.pbkdf2_hmac(
        "sha256",
        f"{int(user_id)}:{raw_otp}".encode("utf-8"),
        salt_bytes,
        _OTP_PBKDF2_ITERATIONS,
    ).hex()
    return hmac.compare_digest(candidate_digest, expected_digest)


def _cfg_int(name, default):
    if has_app_context() and name in current_app.config:
        return int(current_app.config[name])
    return int(getattr(Config, name, default))


def _utc_now_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def create_email_verification_token(user_id, ttl_hours=None, cursor=None):
    """Invalidate older unused tokens and store a new hashed email verification token."""
    hours = int(_cfg_int("EMAIL_VERIFICATION_TTL_HOURS", 24) if ttl_hours is None else ttl_hours)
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
    minutes = int(_cfg_int("PASSWORD_RESET_TTL_MINUTES", 30) if ttl_minutes is None else ttl_minutes)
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
            "UPDATE password_reset_otps SET used_at = UTC_TIMESTAMP() WHERE user_id = %s AND used_at IS NULL",
            (row["user_id"],),
        )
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


def create_password_reset_otp(
    user_id,
    ttl_minutes=None,
    max_attempts=None,
    cooldown_seconds=None,
):
    """Generate a CSPRNG 6-digit OTP, enforce resend cooldown, and invalidate prior OTPs."""
    ttl = int(_cfg_int("PASSWORD_RESET_OTP_TTL_MINUTES", 5) if ttl_minutes is None else ttl_minutes)
    attempts_limit = int(
        _cfg_int("PASSWORD_RESET_OTP_MAX_ATTEMPTS", 5) if max_attempts is None else max_attempts
    )
    cooldown = int(
        _cfg_int("PASSWORD_RESET_OTP_RESEND_COOLDOWN_SECONDS", 60)
        if cooldown_seconds is None
        else cooldown_seconds
    )
    now = _utc_now_naive()

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT id, resend_available_at, expires_at, used_at
            FROM password_reset_otps
            WHERE user_id = %s AND used_at IS NULL
            ORDER BY id DESC
            LIMIT 1
            FOR UPDATE
            """,
            (int(user_id),),
        )
        latest = cur.fetchone()
        if latest and latest["expires_at"] > now and latest["resend_available_at"] > now:
            retry_after = max(1, int((latest["resend_available_at"] - now).total_seconds() + 0.999))
            return {
                "created": False,
                "reason": "cooldown",
                "retry_after_seconds": retry_after,
            }

        # Invalidate every previous unused OTP for this user before issuing a new one.
        cur.execute(
            """
            UPDATE password_reset_otps
            SET used_at = UTC_TIMESTAMP()
            WHERE user_id = %s AND used_at IS NULL
            """,
            (int(user_id),),
        )

        raw_otp = f"{secrets.randbelow(1_000_000):06d}"
        otp_hash = _hash_otp(user_id, raw_otp)
        expires_at = now + timedelta(minutes=ttl)
        resend_available_at = now + timedelta(seconds=cooldown)

        cur.execute(
            """
            INSERT INTO password_reset_otps (
                user_id, otp_hash, attempts, max_attempts, resend_available_at, expires_at
            )
            VALUES (%s, %s, 0, %s, %s, %s)
            """,
            (int(user_id), otp_hash, attempts_limit, resend_available_at, expires_at),
        )

    return {
        "created": True,
        "otp": raw_otp,
        "ttl_minutes": ttl,
        "max_attempts": attempts_limit,
        "cooldown_seconds": cooldown,
        "expires_at": expires_at,
        "resend_available_at": resend_available_at,
    }


def verify_password_reset_otp(user_id, raw_otp):
    """Verify a single-use 6-digit OTP atomically with attempt limiting and expiry checks."""
    clean_otp = str(raw_otp or "").strip()
    if not _OTP_REGEX.match(clean_otp):
        return {"valid": False, "reason": "invalid_format"}

    now = _utc_now_naive()
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT id, user_id, otp_hash, attempts, max_attempts, expires_at, verified_at, used_at
            FROM password_reset_otps
            WHERE user_id = %s
            ORDER BY id DESC
            LIMIT 1
            FOR UPDATE
            """,
            (int(user_id),),
        )
        row = cur.fetchone()
        if not row:
            return {"valid": False, "reason": "invalid"}

        if row["used_at"] is not None or row["verified_at"] is not None:
            return {"valid": False, "reason": "reused"}

        if row["expires_at"] < now:
            cur.execute(
                "UPDATE password_reset_otps SET used_at = UTC_TIMESTAMP() WHERE id = %s AND used_at IS NULL",
                (row["id"],),
            )
            return {"valid": False, "reason": "expired"}

        attempts = int(row["attempts"] or 0)
        max_attempts = int(row["max_attempts"] or 5)
        if attempts >= max_attempts:
            cur.execute(
                "UPDATE password_reset_otps SET used_at = UTC_TIMESTAMP() WHERE id = %s AND used_at IS NULL",
                (row["id"],),
            )
            return {"valid": False, "reason": "max_attempts", "attempts_remaining": 0}

        if not _verify_otp_hash(user_id, clean_otp, row["otp_hash"]):
            new_attempts = attempts + 1
            remaining = max(0, max_attempts - new_attempts)
            if new_attempts >= max_attempts:
                cur.execute(
                    """
                    UPDATE password_reset_otps
                    SET attempts = %s, used_at = UTC_TIMESTAMP()
                    WHERE id = %s
                    """,
                    (new_attempts, row["id"]),
                )
                return {"valid": False, "reason": "max_attempts", "attempts_remaining": 0}
            cur.execute(
                "UPDATE password_reset_otps SET attempts = %s WHERE id = %s",
                (new_attempts, row["id"]),
            )
            return {"valid": False, "reason": "invalid", "attempts_remaining": remaining}

        reset_token = secrets.token_urlsafe(32)
        reset_token_hash = _hash_token(reset_token)
        cur.execute(
            """
            UPDATE password_reset_otps
            SET verified_at = %s,
                reset_token_hash = %s
            WHERE id = %s AND verified_at IS NULL AND used_at IS NULL
            """,
            (now, reset_token_hash, row["id"]),
        )
        if cur.rowcount != 1:
            return {"valid": False, "reason": "reused"}

    return {"valid": True, "reset_token": reset_token}


def consume_password_reset_otp_token(raw_reset_token, new_password_hash):
    """Consume a verified OTP reset token, update password, and revoke all existing sessions."""
    if not raw_reset_token or not isinstance(raw_reset_token, str):
        return None
    token_hash = _hash_token(raw_reset_token.strip())
    now = _utc_now_naive()

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT id, user_id, expires_at, verified_at, used_at
            FROM password_reset_otps
            WHERE reset_token_hash = %s
            LIMIT 1
            FOR UPDATE
            """,
            (token_hash,),
        )
        row = cur.fetchone()
        if not row or row["verified_at"] is None or row["used_at"] is not None:
            return None

        valid_until = max(
            row["expires_at"],
            row["verified_at"] + timedelta(minutes=_OTP_RESET_SESSION_GRACE_MINUTES),
        )
        if valid_until < now:
            cur.execute(
                "UPDATE password_reset_otps SET used_at = UTC_TIMESTAMP() WHERE id = %s AND used_at IS NULL",
                (row["id"],),
            )
            return None

        cur.execute(
            "UPDATE password_reset_otps SET used_at = UTC_TIMESTAMP() WHERE id = %s AND used_at IS NULL",
            (row["id"],),
        )
        if cur.rowcount != 1:
            return None

        # Invalidate any other unused reset tokens/OTPs for this user.
        cur.execute(
            "UPDATE password_reset_otps SET used_at = UTC_TIMESTAMP() WHERE user_id = %s AND used_at IS NULL",
            (row["user_id"],),
        )
        cur.execute(
            "UPDATE password_reset_tokens SET used_at = UTC_TIMESTAMP() WHERE user_id = %s AND used_at IS NULL",
            (row["user_id"],),
        )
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
