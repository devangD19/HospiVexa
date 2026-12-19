"""Immutable admin security audit logging helper."""

import json
import logging
from flask import has_request_context, request
from database.db import db_cursor

logger = logging.getLogger(__name__)

_SENSITIVE_KEYS = {"password", "current_password", "new_password", "password_hash", "token", "access_token", "secret"}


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


def log_admin_action(admin_id, action, resource_type=None, resource_id=None, details=None, ip_address=None):
    """Record a security-relevant admin action without failing the caller on log errors."""
    if ip_address is None and has_request_context():
        ip_address = request.remote_addr or None

    payload = None
    if details is not None:
        payload = json.dumps(_sanitize_details(details), default=str)

    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                INSERT INTO admin_audit_logs
                    (admin_id, action, resource_type, resource_id, details_json, ip_address)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    admin_id,
                    str(action)[:80],
                    str(resource_type)[:60] if resource_type else None,
                    str(resource_id)[:64] if resource_id is not None else None,
                    payload,
                    str(ip_address)[:64] if ip_address else None,
                ),
            )
    except Exception as exc:
        logger.warning("Failed to record admin audit log (%s): %s", action, exc)
