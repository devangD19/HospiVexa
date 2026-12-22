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
    "super_admin": "Platform Admin",
    "admin": "Hospital Admin",
    "campaign_manager": "Campaign Manager",
    "staff": "Hospital Staff",
}
ALLOWED_ROLES = set(ROLE_LABELS.keys())
HOSPITAL_ROLES = {"admin", "campaign_manager", "staff"}
ADMIN_MANAGEABLE_ROLES = {"campaign_manager", "staff"}


def serialize_admin(admin):
    """Return safe public user fields without password_hash or internal token metadata."""
    role = admin["role"]
    return {
        "id": admin["id"],
        "hospital_id": admin.get("hospital_id"),
        "full_name": admin["full_name"],
        "email": admin["email"],
        "mobile_number": admin.get("mobile_number"),
        "role": role,
        "role_label": ROLE_LABELS.get(role, role),
        "is_active": bool(admin.get("is_active", True)),
        "email_verified": bool(admin.get("email_verified", False)),
        "hospital_name": admin.get("hospital_name"),
        "hospital_verification_status": admin.get("hospital_verification_status"),
        "hospital_is_active": (
            bool(admin["hospital_is_active"])
            if admin.get("hospital_is_active") is not None
            else None
        ),
        "created_at": admin.get("created_at"),
    }


def _get_jwt_secret():
    if has_app_context():
        return current_app.config.get("JWT_SECRET_KEY") or Config.JWT_SECRET_KEY
    return Config.JWT_SECRET_KEY


def _get_jwt_expiration_hours(remember_me=False):
    if remember_me:
        if has_app_context():
            return int(current_app.config.get("JWT_REMEMBER_ME_HOURS", Config.JWT_REMEMBER_ME_HOURS))
        return Config.JWT_REMEMBER_ME_HOURS
    if has_app_context():
        return int(current_app.config.get("JWT_EXPIRATION_HOURS", Config.JWT_EXPIRATION_HOURS))
    return Config.JWT_EXPIRATION_HOURS


def hash_password(password):
    """Hash a plain-text password securely."""
    if not password or len(password) < 8:
        raise APIError("Password must be at least 8 characters long.", 400)
    if len(password) > 128:
        raise APIError("Password must not exceed 128 characters.", 400)
    return generate_password_hash(password, method="scrypt")


def verify_password(password, password_hash):
    """Verify a plain-text password against a stored hash."""
    if not password or not password_hash or len(password) > 128:
        return False
    return check_password_hash(password_hash, password)


def create_access_token(admin, remember_me=False):
    """Create a signed JWT token with unique jti, hospital_id, and token_version."""
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=_get_jwt_expiration_hours(remember_me=bool(remember_me)))
    payload = {
        "jti": uuid.uuid4().hex,
        "sub": str(admin["id"]),
        "email": admin["email"],
        "role": admin["role"],
        "hid": admin.get("hospital_id"),
        "tv": int(admin.get("token_version") or 1),
        "rm": bool(remember_me),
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


def load_admin_with_hospital(admin_id):
    """Load user row joined with its hospital verification state."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT a.id, a.hospital_id, a.full_name, a.email, a.mobile_number,
                   a.role, a.is_active, a.email_verified, a.token_version, a.created_at,
                   h.official_name AS hospital_name,
                   h.verification_status AS hospital_verification_status,
                   h.is_active AS hospital_is_active
            FROM admins a
            LEFT JOIN hospitals h ON a.hospital_id = h.id
            WHERE a.id = %s
            """,
            (int(admin_id),),
        )
        return cur.fetchone()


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

    admin = load_admin_with_hospital(admin_id_int)
    if not admin:
        raise APIError("Account no longer exists.", 401)
    if not admin["is_active"]:
        raise APIError("This account is deactivated.", 403)

    token_tv = payload.get("tv")
    current_tv = int(admin.get("token_version") or 1)
    if token_tv is not None and int(token_tv) != current_tv:
        raise APIError("Session invalidated after password change or role update. Please sign in again.", 401)

    if has_app_context():
        g.current_token_payload = payload
    return admin


def require_auth(roles=None):
    """Protect routes with JWT authentication and optional role check."""

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            admin = get_current_admin_from_header()
            if roles and admin["role"] not in roles:
                raise APIError("You do not have permission to perform this action.", 403)
            g.current_admin = admin
            g.hospital_id = admin.get("hospital_id")
            return func(*args, **kwargs)

        return wrapper

    return decorator


def require_platform_admin():
    """Restrict route strictly to Platform Admin (super_admin with no hospital_id)."""

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            admin = get_current_admin_from_header()
            if admin["role"] != "super_admin" or admin.get("hospital_id") is not None:
                raise APIError("Platform Admin access required.", 403)
            g.current_admin = admin
            g.hospital_id = None
            return func(*args, **kwargs)

        return wrapper

    return decorator


def require_hospital_access(roles=None, allow_unverified=False):
    """Enforce hospital tenant isolation from server-side DB context (NEVER from request body).

    Self-service SaaS model:
    - No manual Platform Admin approval is required for normal workspace access.
    - Email verification remains mandatory as an account-security control.
    - Platform Admins remain blocked from unrestricted access to patient/campaign data.
    - Suspended or rejected hospitals remain strictly blocked as a platform safety control.
    """

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            admin = get_current_admin_from_header()
            if admin["role"] == "super_admin" or admin.get("hospital_id") is None:
                raise APIError(
                    "Platform Admins manage platform operations and cannot directly access hospital patient records or campaigns.",
                    403,
                )
            if roles and admin["role"] not in roles:
                raise APIError("You do not have permission to perform this action.", 403)

            if not allow_unverified:
                if not admin.get("email_verified"):
                    raise APIError(
                        "Please verify your email address before accessing your hospital workspace.",
                        403,
                        {"reason": "email_not_verified"},
                    )
                h_status = admin.get("hospital_verification_status")
                if h_status in {"suspended", "rejected"} or not admin.get("hospital_is_active"):
                    raise APIError(
                        f"Your hospital workspace is currently '{h_status}'. "
                        "Access is restricted. Please contact Platform Admin for assistance.",
                        403,
                        {
                            "reason": "hospital_restricted",
                            "verification_status": h_status,
                        },
                    )

            g.current_admin = admin
            g.hospital_id = int(admin["hospital_id"])
            return func(*args, **kwargs)

        return wrapper

    return decorator
