from flask import Blueprint, g, jsonify, request

from database.db import db_cursor
from services.auth_service import (
    create_access_token,
    get_current_admin_from_header,
    hash_password,
    require_auth,
    verify_password,
)
from services.errors import APIError
from services.validation import validate_email, validate_required_fields

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")
ALLOWED_ROLES = {"super_admin", "admin", "staff"}


@auth_bp.route("/status", methods=["GET"])
def auth_status():
    """Indicate whether an initial admin account already exists (for first-run setup)."""
    with db_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS admin_count FROM admins")
        row = cur.fetchone()
    return jsonify({"initialized": row["admin_count"] > 0}), 200


@auth_bp.route("/register", methods=["POST"])
def register_admin():
    """Create the first super_admin publicly, or subsequent admins by a super_admin."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["full_name", "email", "password"])

    full_name = data["full_name"].strip()
    email = validate_email(data["email"])
    password_hash = hash_password(data["password"])

    with db_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS admin_count FROM admins")
        admin_count = cur.fetchone()["admin_count"]

    if admin_count == 0:
        role = "super_admin"
    else:
        current_admin = get_current_admin_from_header()
        if current_admin["role"] != "super_admin":
            raise APIError("Only a super_admin can register new admin accounts.", 403)
        role = (data.get("role") or "admin").strip().lower()
        if role not in ALLOWED_ROLES:
            raise APIError(f"Invalid role. Allowed roles: {', '.join(sorted(ALLOWED_ROLES))}.", 400)

    with db_cursor() as cur:
        cur.execute("SELECT id FROM admins WHERE email = %s", (email,))
        if cur.fetchone():
            raise APIError("An admin with this email already exists.", 409)

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO admins (full_name, email, password_hash, role, is_active)
            VALUES (%s, %s, %s, %s, TRUE)
            """,
            (full_name, email, password_hash, role),
        )
        new_id = cur.lastrowid

    with db_cursor() as cur:
        cur.execute(
            "SELECT id, full_name, email, role, is_active, created_at FROM admins WHERE id = %s",
            (new_id,),
        )
        admin = cur.fetchone()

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
        raise APIError("Invalid email or password.", 401)
    if not admin["is_active"]:
        raise APIError("This admin account is deactivated.", 403)

    token = create_access_token(admin)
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
