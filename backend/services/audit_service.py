"""Immutable admin security audit logging helper."""

import json
import logging
from flask import g, has_app_context, has_request_context, request
from database.db import db_cursor

logger = logging.getLogger(__name__)

_SENSITIVE_KEYS = {
    "password",
    "current_password",
    "new_password",
    "confirm_password",
    "password_hash",
    "token",
    "reset_token",
    "access_token",
    "secret",
    "app_secret",
    "webhook_verify_token",
    "otp",
    "otp_code",
    "otp_hash",
}


def _sanitize_details(details):
    if details is None:
        return None
    if isinstance(details, dict):
        return {
            k: ("[REDACTED]" if str(k).lower() in _SENSITIVE_KEYS else _sanitize_details(v))
            for k, v in details.items()
        }
    if isinstance(details, list):
        return [_sanitize_details(item) for item in details]
    return details


def _resolve_hospital_id(admin_id, hospital_id):
    """Resolve trusted server-side hospital_id (never from untrusted frontend input).

    Platform Admin events legitimately use NULL hospital_id.
    Hospital-level events resolve from explicit server-side argument, authenticated
    request context (`g`), or the referenced `admin_id` DB row.
    """
    if hospital_id is not None:
        return int(hospital_id)
    if has_app_context():
        ctx_hid = getattr(g, "hospital_id", None)
        if ctx_hid is not None:
            return int(ctx_hid)
        ctx_admin = getattr(g, "current_admin", None)
        if isinstance(ctx_admin, dict):
            if ctx_admin.get("role") == "super_admin":
                return None
            if ctx_admin.get("hospital_id") is not None:
                return int(ctx_admin["hospital_id"])
    if admin_id is not None:
        try:
            with db_cursor() as cur:
                cur.execute("SELECT role, hospital_id FROM admins WHERE id = %s LIMIT 1", (int(admin_id),))
                row = cur.fetchone()
                if row and row.get("role") != "super_admin" and row.get("hospital_id") is not None:
                    return int(row["hospital_id"])
        except Exception:
            return None
    return None


def log_admin_action(
    admin_id,
    action,
    resource_type=None,
    resource_id=None,
    details=None,
    ip_address=None,
    hospital_id=None,
):
    """Record a security-relevant admin action without failing the caller on log errors."""
    if ip_address is None and has_request_context():
        ip_address = request.remote_addr or None

    resolved_hospital_id = _resolve_hospital_id(admin_id, hospital_id)
    payload = None
    if details is not None:
        payload = json.dumps(_sanitize_details(details), default=str)

    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                INSERT INTO admin_audit_logs
                    (admin_id, hospital_id, action, resource_type, resource_id, details_json, ip_address)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    admin_id,
                    resolved_hospital_id,
                    str(action)[:80],
                    str(resource_type)[:60] if resource_type else None,
                    str(resource_id)[:64] if resource_id is not None else None,
                    payload,
                    str(ip_address)[:64] if ip_address else None,
                ),
            )
    except Exception as exc:
        logger.warning("Failed to record admin audit log (%s): %s", action, exc)
