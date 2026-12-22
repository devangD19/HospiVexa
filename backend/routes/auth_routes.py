from flask import Blueprint, current_app, g, jsonify, request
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
    load_admin_with_hospital,
    require_auth,
    revoke_token,
    serialize_admin,
    verify_password,
)
from services.email_service import (
    clear_local_email_previews,
    delete_local_email_preview,
    is_email_configured,
    is_local_email_preview_enabled,
    list_local_email_previews,
    send_email,
)
from services.errors import APIError
from services.hospital_service import evaluate_and_activate_hospital, validate_password_strength
from services.rate_limiter import get_client_ip, rate_limit
from services.token_service import (
    consume_email_verification_token,
    consume_password_reset_otp_token,
    consume_password_reset_token,
    create_email_verification_token,
    create_password_reset_otp,
    create_password_reset_token,
    verify_password_reset_otp,
)
from services.validation import validate_email, validate_required_fields

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")
_FIRST_ADMIN_LOCK_NAME = "hospivexa_first_admin_reg"


def _login_rate_key():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip().lower()[:190]
    return f"{get_client_ip()}:{email}"


def _app_base_url():
    return str(current_app.config.get("APP_BASE_URL", Config.APP_BASE_URL)).rstrip("/")


def _require_local_email_preview():
    """Strictly disable dev email preview in production and for non-loopback callers."""
    if Config.is_production(current_app.config) or not is_local_email_preview_enabled():
        raise APIError("Not found.", 404)
    if request.remote_addr not in {"127.0.0.1", "::1"}:
        raise APIError("Local email preview is restricted to localhost requests only.", 403)


@auth_bp.route("/status", methods=["GET"])
def auth_status():
    """Report initialization status and honest auth/email/isolation flags."""
    email_ready = is_email_configured()
    preview_ready = is_local_email_preview_enabled()
    with db_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS admin_count FROM admins")
        row = cur.fetchone()
    return jsonify({
        "initialized": row["admin_count"] > 0,
        "password_reset_available": email_ready or preview_ready,
        "otp_reset_available": email_ready or preview_ready,
        "email_configured": email_ready,
        "local_email_preview_enabled": preview_ready,
        "local_otp_enabled": preview_ready,
        "otp_ttl_minutes": int(
            current_app.config.get("PASSWORD_RESET_OTP_TTL_MINUTES", Config.PASSWORD_RESET_OTP_TTL_MINUTES)
        ),
        "otp_resend_cooldown_seconds": int(
            current_app.config.get(
                "PASSWORD_RESET_OTP_RESEND_COOLDOWN_SECONDS",
                Config.PASSWORD_RESET_OTP_RESEND_COOLDOWN_SECONDS,
            )
        ),
        "multi_hospital_isolation": True,
        "roles": [
            {"value": code, "label": label}
            for code, label in ROLE_LABELS.items()
        ],
    }), 200


@auth_bp.route("/verify-email", methods=["POST"])
@rate_limit("auth_verify_email", 20, 600)
def verify_email():
    """Consume a single-use expiring email verification token."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["token"])
    user_id = consume_email_verification_token(data["token"])
    if not user_id:
        raise APIError("Verification link is invalid or has expired.", 400)
    verified_user = load_admin_with_hospital(user_id)
    if verified_user and verified_user.get("hospital_id"):
        evaluate_and_activate_hospital(verified_user["hospital_id"])
    log_admin_action(user_id, "auth.email_verified", resource_type="admin", resource_id=user_id)
    return jsonify({"message": "Email verified successfully. Your hospital workspace is now active."}), 200


@auth_bp.route("/resend-verification", methods=["POST"])
@require_auth()
@rate_limit("auth_resend_verify", 5, 600)
def resend_verification():
    """Regenerate and send email verification token if SMTP is configured."""
    user = g.current_admin
    if user.get("email_verified"):
        return jsonify({"message": "Email is already verified.", "email_sent": False}), 200

    raw_token, _ = create_email_verification_token(user["id"])
    verify_url = f"{_app_base_url()}/verify-email?token={raw_token}"
    result = send_email(
        to_email=user["email"],
        subject="Verify your Hospivexa account email",
        body_text=(
            f"Hello {user['full_name']},\n\n"
            f"Please verify your email address using this single-use link:\n{verify_url}\n"
        ),
        category="email_verification",
    )
    if result.get("sent"):
        return jsonify({
            "message": "Verification email sent.",
            "email_sent": True,
            "email_captured_locally": False,
            "mode": "smtp",
        }), 200
    if result.get("captured_locally"):
        return jsonify({
            "message": (
                "LOCAL EMAIL PREVIEW: SMTP is not configured, so no real email was sent. "
                "Open the Local Email Preview mailbox to inspect your verification link."
            ),
            "email_sent": False,
            "email_captured_locally": True,
            "mode": "local_email_preview",
        }), 200
    raise APIError(
        "SMTP email delivery is not configured on this server. No verification email has been sent.",
        503,
        {"reason": result.get("reason", "smtp_not_configured")},
    )


@auth_bp.route("/forgot-password", methods=["POST"])
@rate_limit(
    "auth_forgot_password",
    Config.REGISTER_RATE_LIMIT_MAX,
    Config.REGISTER_RATE_LIMIT_WINDOW_SECONDS,
)
def forgot_password():
    """Secure, non-enumerating forgot-password endpoint.

    Honest behavior: returns 503 if SMTP email infrastructure is unconfigured.
    """
    data = request.get_json(silent=True)
    validate_required_fields(data, ["email"])
    email = validate_email(data["email"])

    email_ready = is_email_configured()
    preview_ready = is_local_email_preview_enabled()

    if not email_ready and not preview_ready:
        log_admin_action(None, "auth.password_reset_unavailable", resource_type="auth")
        raise APIError(
            "Automated password recovery is not enabled because email delivery (SMTP) "
            "is not configured on this server. No reset email or OTP has been sent. "
            "Please contact your Platform Admin or Hospital Admin.",
            503,
            {"reason": "email_infrastructure_unavailable"},
        )

    with db_cursor() as cur:
        cur.execute("SELECT id, full_name, email, is_active FROM admins WHERE email = %s", (email,))
        user = cur.fetchone()

    if user and user["is_active"]:
        raw_token, _ = create_password_reset_token(user["id"])
        reset_url = f"{_app_base_url()}/reset-password?token={raw_token}"
        send_email(
            to_email=user["email"],
            subject="Hospivexa password reset request",
            body_text=(
                f"Hello {user['full_name']},\n\n"
                f"Use this single-use link (expires in {Config.PASSWORD_RESET_TTL_MINUTES} minutes) "
                f"to reset your password:\n{reset_url}\n\n"
                "If you did not request this, you can safely ignore this email."
            ),
            category="password_reset",
        )

    if email_ready:
        # Generic response prevents user enumeration
        return jsonify({
            "message": "If an active account matches that email, a password reset link has been sent.",
            "email_sent": True,
            "email_captured_locally": False,
            "mode": "smtp",
        }), 200

    # Generic response in local preview mode too (no user enumeration, no raw token exposed!)
    return jsonify({
        "message": (
            "LOCAL EMAIL PREVIEW: SMTP is not configured, so no real email was sent. "
            "If an active account matches that email, a password reset message was captured "
            "in the Local Email Preview mailbox."
        ),
        "email_sent": False,
        "email_captured_locally": True,
        "mode": "local_email_preview",
    }), 200


@auth_bp.route("/dev/email-previews", methods=["GET"])
def get_dev_email_previews():
    """Dev/demo-only, localhost-only mailbox listing captured verification & reset previews."""
    _require_local_email_preview()
    return jsonify({
        "mode": "local_email_preview",
        "notice": "LOCAL EMAIL PREVIEW — Messages shown here were NOT delivered over SMTP.",
        "previews": list_local_email_previews(limit=50),
    }), 200


@auth_bp.route("/dev/email-previews/<preview_id>", methods=["DELETE"])
def remove_dev_email_preview(preview_id):
    _require_local_email_preview()
    deleted = delete_local_email_preview(preview_id)
    if not deleted:
        raise APIError("Preview message not found.", 404)
    return jsonify({"message": "Preview deleted."}), 200


@auth_bp.route("/dev/email-previews", methods=["DELETE"])
def purge_dev_email_previews():
    _require_local_email_preview()
    removed = clear_local_email_previews()
    return jsonify({"message": f"Cleared {removed} preview message(s).", "removed": removed}), 200


@auth_bp.route("/forgot-password/request-otp", methods=["POST"])
@rate_limit(
    "auth_forgot_password_otp",
    Config.REGISTER_RATE_LIMIT_MAX,
    Config.REGISTER_RATE_LIMIT_WINDOW_SECONDS,
)
def request_password_reset_otp():
    """Step 1 & Resend: Issue a single-use 6-digit OTP without enumerating emails."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["email"])
    email = validate_email(data["email"])

    email_ready = is_email_configured()
    preview_ready = is_local_email_preview_enabled()
    is_prod = Config.is_production(current_app.config)

    if not email_ready and (is_prod or not preview_ready):
        log_admin_action(None, "auth.password_reset_otp_unavailable", resource_type="auth")
        raise APIError(
            "Password recovery is unavailable because email delivery (SMTP) is not configured "
            "on this server. No OTP has been sent. Please contact your Platform Admin or Hospital Admin.",
            503,
            {"reason": "email_infrastructure_unavailable"},
        )

    cooldown_seconds = int(
        current_app.config.get(
            "PASSWORD_RESET_OTP_RESEND_COOLDOWN_SECONDS",
            Config.PASSWORD_RESET_OTP_RESEND_COOLDOWN_SECONDS,
        )
    )
    ttl_minutes = int(
        current_app.config.get(
            "PASSWORD_RESET_OTP_TTL_MINUTES",
            Config.PASSWORD_RESET_OTP_TTL_MINUTES,
        )
    )

    with db_cursor() as cur:
        cur.execute(
            "SELECT id, hospital_id, full_name, email, is_active FROM admins WHERE email = %s",
            (email,),
        )
        user = cur.fetchone()

    if user and user["is_active"]:
        otp_result = create_password_reset_otp(user["id"])
        if otp_result.get("created"):
            raw_otp = otp_result["otp"]
            expires_str = otp_result["expires_at"].strftime("%Y-%m-%d %H:%M UTC")
            send_email(
                to_email=user["email"],
                subject="Your Hospivexa password reset OTP",
                body_text=(
                    f"Hello {user['full_name']},\n\n"
                    f"Your 6-digit password reset OTP is: {raw_otp}\n\n"
                    f"This code expires in {otp_result['ttl_minutes']} minutes ({expires_str}) "
                    f"and can only be used once (max {otp_result['max_attempts']} attempts).\n\n"
                    "If you did not request this password reset, you can safely ignore this message."
                ),
                category="password_reset_otp",
                metadata=(
                    {"demo_otp": raw_otp, "expires_at": otp_result["expires_at"].isoformat()}
                    if (preview_ready and not email_ready and not is_prod)
                    else None
                ),
            )
            log_admin_action(
                user["id"],
                "auth.password_reset_otp_requested",
                resource_type="admin",
                resource_id=user["id"],
                hospital_id=user.get("hospital_id"),
                details={"mode": "smtp" if email_ready else "local_demo_otp"},
            )
        else:
            log_admin_action(
                user["id"],
                "auth.password_reset_otp_cooldown",
                resource_type="admin",
                resource_id=user["id"],
                hospital_id=user.get("hospital_id"),
                details={"retry_after_seconds": otp_result.get("retry_after_seconds")},
            )

    if email_ready:
        return jsonify({
            "message": "If an active account matches that email, a 6-digit OTP has been sent.",
            "email_sent": True,
            "email_captured_locally": False,
            "mode": "smtp",
            "expires_in_seconds": ttl_minutes * 60,
            "resend_cooldown_seconds": cooldown_seconds,
        }), 200

    # Strictly never expose the OTP directly in any API response; dev/demo inspects Local Email Preview.
    return jsonify({
        "message": (
            "LOCAL DEMO OTP: SMTP is not configured, so no real email was sent. "
            "If an active account matches that email, a 6-digit LOCAL DEMO OTP was captured "
            "in the Local Email Preview mailbox."
        ),
        "email_sent": False,
        "email_captured_locally": True,
        "mode": "local_email_preview",
        "expires_in_seconds": ttl_minutes * 60,
        "resend_cooldown_seconds": cooldown_seconds,
    }), 200


@auth_bp.route("/forgot-password/verify-otp", methods=["POST"])
@rate_limit("auth_verify_otp", 20, 600)
def verify_reset_otp():
    """Step 2: Verify the 6-digit OTP and issue a short-lived single-use reset token."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["email", "otp"])
    email = validate_email(data["email"])
    otp = str(data.get("otp") or "").strip()

    with db_cursor() as cur:
        cur.execute(
            "SELECT id, hospital_id, is_active FROM admins WHERE email = %s",
            (email,),
        )
        user = cur.fetchone()

    if not user or not user["is_active"]:
        raise APIError("Invalid or expired OTP. Please check the code or request a new one.", 400)

    result = verify_password_reset_otp(user["id"], otp)
    if not result.get("valid"):
        reason = result.get("reason")
        log_admin_action(
            user["id"],
            "auth.password_reset_otp_failed",
            resource_type="admin",
            resource_id=user["id"],
            hospital_id=user.get("hospital_id"),
            details={"reason": reason},
        )
        if reason == "expired":
            raise APIError("This OTP has expired. Please request a new OTP.", 400, {"reason": "expired"})
        if reason == "reused":
            raise APIError("This OTP has already been used or invalidated. Please request a new OTP.", 400, {"reason": "reused"})
        if reason == "max_attempts":
            raise APIError(
                "Maximum verification attempts reached. This OTP has been invalidated; please request a new OTP.",
                429,
                {"reason": "max_attempts", "attempts_remaining": 0},
            )
        if reason == "invalid_format":
            raise APIError("Please enter a valid 6-digit numeric OTP.", 400, {"reason": "invalid_format"})
        remaining = result.get("attempts_remaining")
        details = {"reason": "invalid"}
        if remaining is not None:
            details["attempts_remaining"] = remaining
            msg = f"Invalid OTP. {remaining} attempt(s) remaining."
        else:
            msg = "Invalid OTP. Please check the code and try again."
        raise APIError(msg, 400, details)

    log_admin_action(
        user["id"],
        "auth.password_reset_otp_verified",
        resource_type="admin",
        resource_id=user["id"],
        hospital_id=user.get("hospital_id"),
    )
    return jsonify({
        "message": "OTP verified successfully. Please set your new password.",
        "reset_token": result["reset_token"],
    }), 200


@auth_bp.route("/forgot-password/reset-password", methods=["POST"])
@rate_limit("auth_reset_password_otp", 10, 600)
def reset_password_with_otp():
    """Step 3: Reset password using verified OTP reset token and revoke all existing sessions."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["reset_token", "new_password"])
    if "confirm_password" in data and data.get("new_password") != data.get("confirm_password"):
        raise APIError("New password and confirm password do not match.", 400)
    validate_password_strength(data["new_password"])
    new_hash = hash_password(data["new_password"])

    user_id = consume_password_reset_otp_token(data["reset_token"], new_hash)
    if not user_id:
        raise APIError("Password reset session is invalid or has expired. Please restart recovery.", 400)

    log_admin_action(
        user_id,
        "auth.password_reset_completed",
        resource_type="admin",
        resource_id=user_id,
        details={"method": "otp", "sessions_revoked": True},
    )
    return jsonify({
        "message": "Password reset successfully. All previous sessions have been revoked; please sign in."
    }), 200


@auth_bp.route("/reset-password", methods=["POST"])
@rate_limit("auth_reset_password", 10, 600)
def reset_password():
    """Consume a valid expiring single-use reset token and revoke all existing sessions."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["token", "new_password"])
    validate_password_strength(data["new_password"])
    new_hash = hash_password(data["new_password"])

    user_id = consume_password_reset_token(data["token"], new_hash)
    if not user_id:
        raise APIError("Password reset link is invalid or has expired.", 400)

    log_admin_action(
        user_id,
        "auth.password_reset_completed",
        resource_type="admin",
        resource_id=user_id,
        details={"sessions_revoked": True},
    )
    return jsonify({
        "message": "Password reset successfully. All previous sessions have been revoked; please sign in."
    }), 200


@auth_bp.route("/register", methods=["POST"])
@rate_limit(
    "auth_register",
    Config.REGISTER_RATE_LIMIT_MAX,
    Config.REGISTER_RATE_LIMIT_WINDOW_SECONDS,
)
def register_admin():
    """Create the initial Platform Admin atomically, or invite hospital staff by authorized admins.

    Public hospitals MUST register via POST /api/hospitals/register instead.
    - super_admin (Platform Admin): can create super_admin accounts (hospital_id=NULL).
    - admin (Hospital Admin): can create ONLY campaign_manager or staff inside their own hospital_id.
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
    target_hospital_id = None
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
            target_hospital_id = None
            email_verified = True
        else:
            current_admin = get_current_admin_from_header()
            actor_id = current_admin["id"]
            actor_role = current_admin["role"]
            if actor_role not in {"super_admin", "admin"}:
                raise APIError("Only authorized administrators can create new accounts.", 403)

            role = (data.get("role") or "staff").strip().lower()
            if role not in ALLOWED_ROLES:
                raise APIError(
                    f"Invalid role. Allowed roles: {', '.join(sorted(ALLOWED_ROLES))}.",
                    400,
                )

            if actor_role == "super_admin":
                if role != "super_admin":
                    req_hid = data.get("hospital_id")
                    if not req_hid:
                        raise APIError("hospital_id is required when creating a hospital user.", 400)
                    target_hospital_id = int(req_hid)
                else:
                    target_hospital_id = None
                email_verified = True
            else:
                if role not in ADMIN_MANAGEABLE_ROLES:
                    raise APIError(
                        "Hospital Admins may only create Campaign Manager or Viewer / Staff accounts.",
                        403,
                    )
                if not current_admin.get("hospital_id"):
                    raise APIError("Your account is not associated with a hospital.", 403)
                target_hospital_id = int(current_admin["hospital_id"])
                email_verified = True

        password_hash = hash_password(data["password"])
        raw_mobile = str(data.get("mobile_number") or "").strip()[:25] or None

        cur.execute("SELECT id FROM admins WHERE email = %s", (email,))
        if cur.fetchone():
            raise APIError("An account with this email already exists.", 409)

        try:
            cur.execute(
                """
                INSERT INTO admins (hospital_id, full_name, email, mobile_number, password_hash, role, is_active, email_verified, token_version)
                VALUES (%s, %s, %s, %s, %s, %s, TRUE, %s, 1)
                """,
                (target_hospital_id, full_name, email, raw_mobile, password_hash, role, email_verified),
            )
            new_id = cur.lastrowid
            conn.commit()
        except IntegrityError as exc:
            conn.rollback()
            raise APIError("An account with this email already exists.", 409) from exc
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

    admin = load_admin_with_hospital(new_id)
    log_admin_action(
        actor_id or admin["id"],
        "admin.registered",
        resource_type="admin",
        resource_id=admin["id"],
        details={
            "email": admin["email"],
            "role": admin["role"],
            "hospital_id": admin.get("hospital_id"),
            "bootstrap": actor_id is None,
        },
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
    """Authenticate Platform Admin or hospital user account and return role/status context."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["email", "password"])

    email = validate_email(data["email"])
    password = data["password"]

    with db_cursor() as cur:
        cur.execute(
            "SELECT id, password_hash, is_active FROM admins WHERE email = %s",
            (email,),
        )
        auth_row = cur.fetchone()

    if not auth_row or not verify_password(password, auth_row["password_hash"]):
        log_admin_action(
            auth_row["id"] if auth_row else None,
            "auth.login_failed",
            resource_type="admin",
            resource_id=auth_row["id"] if auth_row else None,
            details={"email": email},
        )
        raise APIError("Invalid email or password.", 401)
    if not auth_row["is_active"]:
        log_admin_action(
            auth_row["id"],
            "auth.login_blocked_inactive",
            resource_type="admin",
            resource_id=auth_row["id"],
            details={"email": email},
        )
        raise APIError("This account is deactivated.", 403)

    admin = load_admin_with_hospital(auth_row["id"])
    remember_me = bool(data.get("remember_me", False))
    token = create_access_token(admin, remember_me=remember_me)
    status_notice = None
    if admin["role"] != "super_admin":
        h_status = admin.get("hospital_verification_status")
        if h_status in {"suspended", "rejected"} or admin.get("hospital_is_active") is False:
            status_notice = "Your hospital workspace is currently suspended. Contact Platform Admin for assistance."
        elif not admin.get("email_verified"):
            status_notice = "Your email address is not verified yet. Verify your email to unlock your hospital workspace."
    log_admin_action(
        admin["id"],
        "auth.login_success",
        resource_type="admin",
        resource_id=admin["id"],
        hospital_id=admin.get("hospital_id"),
        details={"hospital_id": admin.get("hospital_id"), "remember_me": remember_me},
    )
    payload = {
        "message": "Login successful.",
        "access_token": token,
        "token_type": "Bearer",
        "remember_me": remember_me,
        "admin": serialize_admin(admin),
    }
    if status_notice:
        payload["status_notice"] = status_notice
    return jsonify(payload), 200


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
    """Return the authenticated user's profile and hospital verification state."""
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
    """List accounts scoped to the caller's hospital (or platform accounts for Platform Admin)."""
    actor = g.current_admin
    with db_cursor() as cur:
        if actor["role"] == "super_admin" and actor.get("hospital_id") is None:
            cur.execute(
                """
                SELECT a.id, a.hospital_id, a.full_name, a.email, a.mobile_number,
                       a.role, a.is_active, a.email_verified, a.created_at,
                       h.official_name AS hospital_name
                FROM admins a
                LEFT JOIN hospitals h ON a.hospital_id = h.id
                ORDER BY a.id ASC
                """
            )
        else:
            cur.execute(
                """
                SELECT a.id, a.hospital_id, a.full_name, a.email, a.mobile_number,
                       a.role, a.is_active, a.email_verified, a.created_at,
                       h.official_name AS hospital_name
                FROM admins a
                LEFT JOIN hospitals h ON a.hospital_id = h.id
                WHERE a.hospital_id = %s
                ORDER BY a.id ASC
                """,
                (actor["hospital_id"],),
            )
        admins = [serialize_admin(row) for row in cur.fetchall()]
    return jsonify({"admins": admins}), 200


@auth_bp.route("/admins/<int:target_id>", methods=["PATCH"])
@require_auth(roles=["super_admin", "admin"])
def update_admin(target_id):
    """Update a user's role or active status strictly within the caller's authority and hospital."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)

    actor = g.current_admin
    target = load_admin_with_hospital(target_id)
    if not target:
        raise APIError("Account not found.", 404)

    if actor["role"] == "admin":
        # Strict cross-hospital guard
        if target.get("hospital_id") != actor.get("hospital_id"):
            raise APIError("Account not found.", 404)
        if target["role"] not in ADMIN_MANAGEABLE_ROLES:
            raise APIError(
                "Hospital Admins may only manage Campaign Manager or Viewer / Staff accounts.",
                403,
            )

    new_role = (data.get("role") if "role" in data else target["role"]).strip().lower()
    if new_role not in ALLOWED_ROLES:
        raise APIError(f"Invalid role. Allowed roles: {', '.join(sorted(ALLOWED_ROLES))}.", 400)
    if actor["role"] == "admin" and new_role not in ADMIN_MANAGEABLE_ROLES:
        raise APIError(
            "Hospital Admins may only assign Campaign Manager or Viewer / Staff roles.",
            403,
        )

    new_active = bool(data["is_active"]) if "is_active" in data else bool(target["is_active"])
    if target_id == actor["id"] and (not new_active or new_role != actor["role"]):
        raise APIError("You cannot deactivate or demote your own account.", 400)

    new_full_name = (
        str(data.get("full_name") or "").strip()[:120]
        if "full_name" in data
        else target["full_name"]
    )
    if not new_full_name:
        raise APIError("full_name cannot be empty.", 400)
    new_mobile = (
        (str(data.get("mobile_number") or "").strip()[:25] or None)
        if "mobile_number" in data
        else target.get("mobile_number")
    )

    bump_tv = 1 if (not new_active or new_role != target["role"]) else 0
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE admins
            SET full_name = %s,
                mobile_number = %s,
                role = %s,
                is_active = %s,
                token_version = token_version + %s
            WHERE id = %s
            """,
            (new_full_name, new_mobile, new_role, new_active, bump_tv, target_id),
        )

    log_admin_action(
        actor["id"],
        "admin.updated",
        resource_type="admin",
        resource_id=target_id,
        hospital_id=target.get("hospital_id"),
        details={
            "hospital_id": target.get("hospital_id"),
            "previous_role": target["role"],
            "new_role": new_role,
            "previous_active": bool(target["is_active"]),
            "new_active": new_active,
            "profile_fields_updated": ("full_name" in data or "mobile_number" in data),
        },
    )

    updated = load_admin_with_hospital(target_id)
    return jsonify({"message": "Account updated.", "admin": serialize_admin(updated)}), 200
