from datetime import datetime, timedelta, timezone
from functools import wraps
import uuid
from flask import current_app, g, has_app_context, request
import jwt
from werkzeug.security import check_password_hash, generate_password_hash

from config.settings import Config
from database.db import db_cursor
from services.errors import APIError

ROLE_LABELS = {
    "super_admin": "Super Admin",
    "admin": "Hospital Admin",
    "campaign_manager": "Campaign Manager",
    "staff": "Viewer / Staff",
}
ALLOWED_ROLES = set(ROLE_LABELS.keys())
ADMIN_MANAGEABLE_ROLES = {"campaign_manager", "staff"}


def serialize_admin(admin):
    """Return safe public user fields without password_hash or internal token metadata."""
    role = admin["role"]
    return {
        "id": admin["id"],
        "full_name": admin["full_name"],
        "email": admin["email"],
        "role": role,
        "role_label": ROLE_LABELS.get(role, role),
        "is_active": bool(admin.get("is_active", True)),
        "created_at": admin.get("created_at"),
    }


def _get_jwt_secret():
    if has_app_context():
        return current_app.config.get("JWT_SECRET_KEY") or Config.JWT_SECRET_KEY
    return Config.JWT_SECRET_KEY


def _get_jwt_expiration_hours():
    if has_app_context():
        return int(current_app.config.get("JWT_EXPIRATION_HOURS", Config.JWT_EXPIRATION_HOURS))
    return Config.JWT_EXPIRATION_HOURS


def hash_password(password):
    """Hash a plain-text password securely."""
    if not password or len(password) < 8:
        raise APIError("Password must be at least 8 characters long.", 400)
    if len(password) > 128:
        raise APIError("Password must not exceed 128 characters.", 400)
    return generate_password_hash(password)


def verify_password(password, password_hash):
    """Verify a plain-text password against a stored hash."""
    if not password or not password_hash or len(password) > 128:
        return False
    return check_password_hash(password_hash, password)


def create_access_token(admin):
    """Create a signed JWT token with unique jti and token_version for global revocation."""
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=_get_jwt_expiration_hours())
    payload = {
        "jti": uuid.uuid4().hex,
        "sub": str(admin["id"]),
        "email": admin["email"],
        "role": admin["role"],
        "tv": int(admin.get("token_version") or 1),
        "iat": now,
        "exp": exp,
    }
    return jwt.encode(payload, _get_jwt_secret(), algorithm="HS256")


def decode_access_token(token):
    """Decode and validate a JWT access token."""
    try:
        return jwt.decode(token, _get_jwt_secret(), algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise APIError("Authentication token has expired. Please log in again.", 401) from exc
    except jwt.InvalidTokenError as exc:
        raise APIError("Invalid authentication token.", 401) from exc


def is_token_revoked(jti):
    """Return True if the JWT ID has been explicitly revoked."""
    if not jti:
        return False
    with db_cursor() as cur:
        cur.execute("SELECT 1 FROM revoked_tokens WHERE jti = %s LIMIT 1", (jti,))
        return cur.fetchone() is not None


def revoke_token(jti, admin_id, exp_claim):
    """Record a revoked token jti until its natural expiration."""
    if not jti:
        return
    if isinstance(exp_claim, (int, float)):
        expires_at = datetime.fromtimestamp(exp_claim, tz=timezone.utc).replace(tzinfo=None)
    elif isinstance(exp_claim, datetime):
        expires_at = exp_claim.astimezone(timezone.utc).replace(tzinfo=None)
    else:
        expires_at = (datetime.now(timezone.utc) + timedelta(hours=_get_jwt_expiration_hours())).replace(
            tzinfo=None
        )

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO revoked_tokens (jti, admin_id, expires_at)
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE revoked_at = CURRENT_TIMESTAMP
            """,
            (jti, admin_id, expires_at),
        )


def get_current_admin_from_header():
    """Extract Bearer token, check revocation & token_version, and load active user."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise APIError("Missing or invalid Authorization header. Expected 'Bearer <token>'.", 401)

    token = auth_header.split(" ", 1)[1].strip()
    if not token:
        raise APIError("Authentication token is empty.", 401)

    payload = decode_access_token(token)
    jti = payload.get("jti")
    if jti and is_token_revoked(jti):
        raise APIError("Authentication token has been revoked. Please log in again.", 401)

    admin_id = payload.get("sub")
    if not admin_id:
        raise APIError("Invalid token subject.", 401)

    try:
        admin_id_int = int(admin_id)
    except (TypeError, ValueError) as exc:
        raise APIError("Invalid token subject.", 401) from exc

    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, full_name, email, role, is_active, token_version, created_at
            FROM admins
            WHERE id = %s
            """,
            (admin_id_int,),
        )
        admin = cur.fetchone()

    if not admin:
        raise APIError("Account no longer exists.", 401)
    if not admin["is_active"]:
        raise APIError("This account is deactivated.", 403)

    # Reject tokens issued prior to a password change / global session revocation
    token_tv = payload.get("tv")
    current_tv = int(admin.get("token_version") or 1)
    if token_tv is not None and int(token_tv) != current_tv:
        raise APIError("Session invalidated after password change. Please sign in again.", 401)

    if has_app_context():
        g.current_token_payload = payload
    return admin


def require_auth(roles=None):
    """Protect routes with JWT authentication and optional role-based access control."""

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            admin = get_current_admin_from_header()
            if roles and admin["role"] not in roles:
                raise APIError("You do not have permission to perform this action.", 403)
            g.current_admin = admin
            return func(*args, **kwargs)

        return wrapper

    return decorator
