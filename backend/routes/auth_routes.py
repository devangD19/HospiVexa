from flask import Blueprint, g, jsonify, request
from mysql.connector import IntegrityError

from config.settings import Config
from database.db import db_cursor, get_db_connection
from services.audit_service import log_admin_action
from services.auth_service import (
    create_access_token,
    get_current_admin_from_header,
    hash_password,
    require_auth,
    revoke_token,
    verify_password,
)
from services.errors import APIError
from services.rate_limiter import get_client_ip, rate_limit
from services.validation import validate_email, validate_required_fields

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")
ALLOWED_ROLES = {"super_admin", "admin", "staff"}
_FIRST_ADMIN_LOCK_NAME = "hospivexa_first_admin_reg"


def _login_rate_key():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip().lower()[:190]
    return f"{get_client_ip()}:{email}"


@auth_bp.route("/status", methods=["GET"])
def auth_status():
    """Indicate whether an initial admin account already exists (for first-run setup)."""
    with db_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS admin_count FROM admins")
        row = cur.fetchone()
    return jsonify({"initialized": row["admin_count"] > 0}), 200


@auth_bp.route("/register", methods=["POST"])
@rate_limit(
    "auth_register",
    Config.REGISTER_RATE_LIMIT_MAX,
    Config.REGISTER_RATE_LIMIT_WINDOW_SECONDS,
)
def register_admin():
    """Create the first super_admin atomically, or subsequent admins by a super_admin."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["full_name", "email", "password"])

    full_name = data["full_name"].strip()[:120]
    if not full_name:
        raise APIError("full_name cannot be empty.", 400)
    email = validate_email(data["email"])

    # Use a MySQL advisory lock so concurrent first-run requests cannot create two super_admins.
    conn = get_db_connection()
    cur = conn.cursor(dictionary=True)
    lock_acquired = False
    actor_id = None
    try:
        cur.execute("SELECT GET_LOCK(%s, 10) AS acquired", (_FIRST_ADMIN_LOCK_NAME,))
        lock_row = cur.fetchone()
        lock_acquired = bool(lock_row and lock_row["acquired"] == 1)
        if not lock_acquired:
            raise APIError("Registration is busy. Please retry shortly.", 503)

        cur.execute("SELECT COUNT(*) AS admin_count FROM admins")
        admin_count = cur.fetchone()["admin_count"]

        if admin_count == 0:
            role = "super_admin"
        else:
            current_admin = get_current_admin_from_header()
            actor_id = current_admin["id"]
            if current_admin["role"] != "super_admin":
                raise APIError("Only a super_admin can register new admin accounts.", 403)
            role = (data.get("role") or "admin").strip().lower()
            if role not in ALLOWED_ROLES:
                raise APIError(
                    f"Invalid role. Allowed roles: {', '.join(sorted(ALLOWED_ROLES))}.",
                    400,
                )

        # Hash password only after authorization check passes (prevents CPU DoS).
        password_hash = hash_password(data["password"])

        cur.execute("SELECT id FROM admins WHERE email = %s", (email,))
        if cur.fetchone():
            raise APIError("An admin with this email already exists.", 409)

        try:
            cur.execute(
                """
                INSERT INTO admins (full_name, email, password_hash, role, is_active)
                VALUES (%s, %s, %s, %s, TRUE)
                """,
                (full_name, email, password_hash, role),
            )
            new_id = cur.lastrowid
            conn.commit()
        except IntegrityError as exc:
            conn.rollback()
            raise APIError("An admin with this email already exists.", 409) from exc

        cur.execute(
            "SELECT id, full_name, email, role, is_active, created_at FROM admins WHERE id = %s",
            (new_id,),
        )
        admin = cur.fetchone()
    finally:
        if lock_acquired:
            try:
                cur.execute("SELECT RELEASE_LOCK(%s)", (_FIRST_ADMIN_LOCK_NAME,))
                cur.fetchone()
            except Exception:
                pass
        cur.close()
        if conn.is_connected():
            conn.close()

    log_admin_action(
        actor_id or admin["id"],
        "admin.registered",
        resource_type="admin",
        resource_id=admin["id"],
        details={"email": admin["email"], "role": admin["role"], "bootstrap": actor_id is None},
    )

    token = create_access_token(admin)
    return jsonify({
        "message": "Admin registered successfully.",
        "access_token": token,
        "token_type": "Bearer",
        "admin": {
            "id": admin["id"],
            "full_name": admin["full_name"],
            "email": admin["email"],
            "role": admin["role"],
        },
    }), 201


@auth_bp.route("/login", methods=["POST"])
@rate_limit(
    "auth_login_pair",
    Config.LOGIN_RATE_LIMIT_MAX,
    Config.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
    key_func=_login_rate_key,
)
@rate_limit(
    "auth_login_ip",
    Config.LOGIN_RATE_LIMIT_MAX * 3,
    Config.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
)
def login():
    """Authenticate an admin with email and password and issue a JWT token."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["email", "password"])

    email = validate_email(data["email"])
    password = data["password"]

    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, full_name, email, password_hash, role, is_active
            FROM admins
            WHERE email = %s
            """,
            (email,),
        )
        admin = cur.fetchone()

    if not admin or not verify_password(password, admin["password_hash"]):
        log_admin_action(
            admin["id"] if admin else None,
            "auth.login_failed",
            resource_type="admin",
            resource_id=admin["id"] if admin else None,
            details={"email": email},
        )
        raise APIError("Invalid email or password.", 401)
    if not admin["is_active"]:
        log_admin_action(
            admin["id"],
            "auth.login_blocked_inactive",
            resource_type="admin",
            resource_id=admin["id"],
            details={"email": email},
        )
        raise APIError("This admin account is deactivated.", 403)

    token = create_access_token(admin)
    log_admin_action(
        admin["id"],
        "auth.login_success",
        resource_type="admin",
        resource_id=admin["id"],
    )
    return jsonify({
        "message": "Login successful.",
        "access_token": token,
        "token_type": "Bearer",
        "admin": {
            "id": admin["id"],
            "full_name": admin["full_name"],
            "email": admin["email"],
            "role": admin["role"],
        },
    }), 200


@auth_bp.route("/logout", methods=["POST"])
@require_auth()
def logout():
    """Revoke the caller's current JWT access token."""
    payload = getattr(g, "current_token_payload", {}) or {}
    revoke_token(payload.get("jti"), g.current_admin["id"], payload.get("exp"))
    log_admin_action(
        g.current_admin["id"],
        "auth.logout",
        resource_type="admin",
        resource_id=g.current_admin["id"],
    )
    return jsonify({"message": "Logged out successfully."}), 200


@auth_bp.route("/me", methods=["GET"])
@require_auth()
def get_me():
    """Return the authenticated admin's profile."""
    admin = g.current_admin
    return jsonify({
        "admin": {
            "id": admin["id"],
            "full_name": admin["full_name"],
            "email": admin["email"],
            "role": admin["role"],
            "is_active": bool(admin["is_active"]),
        }
    }), 200


@auth_bp.route("/change-password", methods=["POST"])
@require_auth()
def change_password():
    """Allow the logged-in admin to change their password."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["current_password", "new_password"])

    admin_id = g.current_admin["id"]
    with db_cursor() as cur:
        cur.execute("SELECT password_hash FROM admins WHERE id = %s", (admin_id,))
        row = cur.fetchone()

    if not row or not verify_password(data["current_password"], row["password_hash"]):
        raise APIError("Current password is incorrect.", 401)

    new_hash = hash_password(data["new_password"])
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE admins SET password_hash = %s WHERE id = %s",
            (new_hash, admin_id),
        )

    log_admin_action(
        admin_id,
        "auth.password_changed",
        resource_type="admin",
        resource_id=admin_id,
    )
    return jsonify({"message": "Password updated successfully."}), 200


@auth_bp.route("/admins", methods=["GET"])
@require_auth(roles=["super_admin", "admin"])
def list_admins():
    """List admin accounts without exposing password hashes."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, full_name, email, role, is_active, created_at
            FROM admins
            ORDER BY id ASC
            """
        )
        admins = cur.fetchall()
    return jsonify({"admins": admins}), 200


@auth_bp.route("/admins/<int:target_id>", methods=["PATCH"])
@require_auth(roles=["super_admin"])
def update_admin(target_id):
    """Allow super_admin to update another admin's role or active status."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)

    with db_cursor() as cur:
        cur.execute(
            "SELECT id, full_name, email, role, is_active FROM admins WHERE id = %s",
            (target_id,),
        )
        target = cur.fetchone()
    if not target:
        raise APIError("Admin account not found.", 404)

    new_role = (data.get("role") if "role" in data else target["role"]).strip().lower()
    if new_role not in ALLOWED_ROLES:
        raise APIError(f"Invalid role. Allowed roles: {', '.join(sorted(ALLOWED_ROLES))}.", 400)

    new_active = bool(data["is_active"]) if "is_active" in data else bool(target["is_active"])
    if target_id == g.current_admin["id"] and (not new_active or new_role != "super_admin"):
        raise APIError("You cannot deactivate or demote your own super_admin account.", 400)

    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE admins SET role = %s, is_active = %s WHERE id = %s",
            (new_role, new_active, target_id),
        )

    log_admin_action(
        g.current_admin["id"],
        "admin.updated",
        resource_type="admin",
        resource_id=target_id,
        details={
            "previous_role": target["role"],
            "new_role": new_role,
            "previous_active": bool(target["is_active"]),
            "new_active": new_active,
        },
    )

    with db_cursor() as cur:
        cur.execute(
            "SELECT id, full_name, email, role, is_active, created_at FROM admins WHERE id = %s",
            (target_id,),
        )
        updated = cur.fetchone()
    return jsonify({"message": "Admin account updated.", "admin": updated}), 200
