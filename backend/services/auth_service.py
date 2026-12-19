from datetime import datetime, timedelta, timezone
from functools import wraps
from flask import g, request
import jwt
from werkzeug.security import check_password_hash, generate_password_hash

from config.settings import Config
from database.db import db_cursor
from services.errors import APIError


def hash_password(password):
    """Hash a plain-text password securely."""
    if not password or len(password) < 8:
        raise APIError("Password must be at least 8 characters long.", 400)
    return generate_password_hash(password)


def verify_password(password, password_hash):
    """Verify a plain-text password against a stored hash."""
    if not password or not password_hash:
        return False
    return check_password_hash(password_hash, password)


def create_access_token(admin):
    """Create a signed JWT token for an authenticated admin."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(admin["id"]),
        "email": admin["email"],
        "role": admin["role"],
        "iat": now,
        "exp": now + timedelta(hours=Config.JWT_EXPIRATION_HOURS),
    }
    return jwt.encode(payload, Config.JWT_SECRET_KEY, algorithm="HS256")


def decode_access_token(token):
    """Decode and validate a JWT access token."""
    try:
        return jwt.decode(token, Config.JWT_SECRET_KEY, algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise APIError("Authentication token has expired. Please log in again.", 401) from exc
    except jwt.InvalidTokenError as exc:
        raise APIError("Invalid authentication token.", 401) from exc


def get_current_admin_from_header():
    """Extract Bearer token from Authorization header and load active admin."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise APIError("Missing or invalid Authorization header. Expected 'Bearer <token>'.", 401)

    token = auth_header.split(" ", 1)[1].strip()
    if not token:
        raise APIError("Authentication token is empty.", 401)

    payload = decode_access_token(token)
    admin_id = payload.get("sub")
    if not admin_id:
        raise APIError("Invalid token subject.", 401)

    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, full_name, email, role, is_active, created_at
            FROM admins
            WHERE id = %s
            """,
            (int(admin_id),),
        )
        admin = cur.fetchone()

    if not admin:
        raise APIError("Admin account no longer exists.", 401)
    if not admin["is_active"]:
        raise APIError("Admin account is deactivated.", 403)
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
