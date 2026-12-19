from flask import Blueprint, g, jsonify, request
from mysql.connector import IntegrityError

from config.settings import Config
from database.db import db_cursor, get_db_connection
from services.audit_service import log_admin_action
from services.auth_service import (
    ADMIN_MANAGEABLE_ROLES,
    ALLOWED_ROLES,
    ROLE_LABELS,
    create_access_token,
    get_current_admin_from_header,
    hash_password,
    require_auth,
    revoke_token,
    serialize_admin,
    verify_password,
)
from services.errors import APIError
from services.rate_limiter import get_client_ip, rate_limit
from services.validation import validate_email, validate_required_fields

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")
_FIRST_ADMIN_LOCK_NAME = "hospivexa_first_admin_reg"


def _login_rate_key():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip().lower()[:190]
    return f"{get_client_ip()}:{email}"


@auth_bp.route("/status", methods=["GET"])
def auth_status():
    """Report initialization status and honest auth feature availability."""
    with db_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS admin_count FROM admins")
        row = cur.fetchone()
    return jsonify({
        "initialized": row["admin_count"] > 0,
        "password_reset_available": False,
        "email_configured": False,
        "multi_hospital_isolation": False,
        "roles": [
            {"value": code, "label": label}
            for code, label in ROLE_LABELS.items()
        ],
    }), 200


@auth_bp.route("/forgot-password", methods=["POST"])
@rate_limit(
    "auth_forgot_password",
    Config.REGISTER_RATE_LIMIT_MAX,
    Config.REGISTER_RATE_LIMIT_WINDOW_SECONDS,
)
def forgot_password():
    """Validate recovery request without enumerating users or faking email delivery.

    No SMTP/email infrastructure is configured in this deployment, so this endpoint
    honestly reports HTTP 503 instead of pretending a reset email or OTP was sent.
    """
    data = request.get_json(silent=True)
    validate_required_fields(data, ["email"])
    validate_email(data["email"])

    # Do NOT query the admins table (prevents user enumeration) and do NOT issue insecure shortcuts.
    log_admin_action(
        None,
        "auth.password_reset_unavailable",
        resource_type="auth",
    )
    raise APIError(
        "Automated password recovery is not enabled because email delivery (SMTP/provider) "
        "is not configured on this server. No reset email or OTP has been sent. "
        "Please contact your hospital Super Admin to arrange an authorized credential update.",
        503,
        {"reason": "email_infrastructure_unavailable"},
    )


@auth_bp.route("/register", methods=["POST"])
@rate_limit(
    "auth_register",
    Config.REGISTER_RATE_LIMIT_MAX,
    Config.REGISTER_RATE_LIMIT_WINDOW_SECONDS,
)
def register_admin():
    """Create the first super_admin atomically, or subsequent accounts by authorized admins.

    - super_admin may create any role (super_admin, admin, campaign_manager, staff).
    - admin (Hospital Admin) may create ONLY campaign_manager or staff accounts.
    - campaign_manager and staff may NOT create accounts.
    """
    data = request.get_json(silent=True)
    validate_required_fields(data, ["full_name", "email", "password"])

    full_name = data["full_name"].strip()[:120]
    if not full_name:
        raise APIError("full_name cannot be empty.", 400)
    email = validate_email(data["email"])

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
            actor_role = current_admin["role"]
            if actor_role not in {"super_admin", "admin"}:
                raise APIError("Only a Super Admin or Hospital Admin can register new accounts.", 403)

            role = (data.get("role") or "staff").strip().lower()
            if role not in ALLOWED_ROLES:
                raise APIError(
                    f"Invalid role. Allowed roles: {', '.join(sorted(ALLOWED_ROLES))}.",
                    400,
                )
            if actor_role == "admin" and role not in ADMIN_MANAGEABLE_ROLES:
                raise APIError(
                    "Hospital Admins may only create Campaign Manager or Viewer / Staff accounts.",
                    403,
                )

        password_hash = hash_password(data["password"])

        cur.execute("SELECT id FROM admins WHERE email = %s", (email,))
        if cur.fetchone():
            raise APIError("An account with this email already exists.", 409)

        try:
            cur.execute(
                """
                INSERT INTO admins (full_name, email, password_hash, role, is_active, token_version)
                VALUES (%s, %s, %s, %s, TRUE, 1)
                """,
                (full_name, email, password_hash, role),
            )
            new_id = cur.lastrowid
            conn.commit()
        except IntegrityError as exc:
            conn.rollback()
            raise APIError("An account with this email already exists.", 409) from exc

        cur.execute(
            "SELECT id, full_name, email, role, is_active, token_version, created_at FROM admins WHERE id = %s",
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
        "message": "Account created successfully.",
        "access_token": token,
        "token_type": "Bearer",
        "admin": serialize_admin(admin),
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
    """Authenticate a registered hospital account and issue a JWT token."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["email", "password"])

    email = validate_email(data["email"])
    password = data["password"]

    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, full_name, email, password_hash, role, is_active, token_version, created_at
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
        raise APIError("This account is deactivated.", 403)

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
        "admin": serialize_admin(admin),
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
    """Return the authenticated user's profile."""
    return jsonify({"admin": serialize_admin(g.current_admin)}), 200


@auth_bp.route("/change-password", methods=["POST"])
@require_auth()
def change_password():
    """Update password and immediately revoke ALL active sessions for this user."""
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
            """
            UPDATE admins
            SET password_hash = %s,
                token_version = token_version + 1,
                password_changed_at = UTC_TIMESTAMP()
            WHERE id = %s
            """,
            (new_hash, admin_id),
        )

    payload = getattr(g, "current_token_payload", {}) or {}
    revoke_token(payload.get("jti"), admin_id, payload.get("exp"))

    log_admin_action(
        admin_id,
        "auth.password_changed",
        resource_type="admin",
        resource_id=admin_id,
        details={"sessions_revoked": True},
    )
    return jsonify({
        "message": "Password updated. All active sessions have been revoked; please sign in again.",
        "sessions_revoked": True,
    }), 200


@auth_bp.route("/admins", methods=["GET"])
@require_auth(roles=["super_admin", "admin"])
def list_admins():
    """List hospital user accounts without exposing password hashes."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, full_name, email, role, is_active, created_at
            FROM admins
            ORDER BY id ASC
            """
        )
        admins = [serialize_admin(row) for row in cur.fetchall()]
    return jsonify({"admins": admins}), 200


@auth_bp.route("/admins/<int:target_id>", methods=["PATCH"])
@require_auth(roles=["super_admin", "admin"])
def update_admin(target_id):
    """Update a user's role or active status within the caller's authority."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)

    actor = g.current_admin
    with db_cursor() as cur:
        cur.execute(
            "SELECT id, full_name, email, role, is_active, created_at FROM admins WHERE id = %s",
            (target_id,),
        )
        target = cur.fetchone()
    if not target:
        raise APIError("Account not found.", 404)

    new_role = (data.get("role") if "role" in data else target["role"]).strip().lower()
    if new_role not in ALLOWED_ROLES:
        raise APIError(f"Invalid role. Allowed roles: {', '.join(sorted(ALLOWED_ROLES))}.", 400)

    new_active = bool(data["is_active"]) if "is_active" in data else bool(target["is_active"])

    if actor["role"] == "admin":
        if target["role"] not in ADMIN_MANAGEABLE_ROLES:
            raise APIError(
                "Hospital Admins may only manage Campaign Manager or Viewer / Staff accounts.",
                403,
            )
        if new_role not in ADMIN_MANAGEABLE_ROLES:
            raise APIError(
                "Hospital Admins may only assign Campaign Manager or Viewer / Staff roles.",
                403,
            )

    if target_id == actor["id"] and (not new_active or new_role != actor["role"]):
        raise APIError("You cannot deactivate or demote your own account.", 400)

    bump_tv = 1 if (not new_active or new_role != target["role"]) else 0
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE admins
            SET role = %s,
                is_active = %s,
                token_version = token_version + %s
            WHERE id = %s
            """,
            (new_role, new_active, bump_tv, target_id),
        )

    log_admin_action(
        actor["id"],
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
    return jsonify({"message": "Account updated.", "admin": serialize_admin(updated)}), 200
