"""Multi-hospital onboarding, profile wizard, private document storage, and verification workflow."""

import hashlib
import logging
import os
from pathlib import Path
import re
import uuid
from flask import current_app, has_app_context
from mysql.connector import IntegrityError

from config.settings import Config
from database.db import db_cursor
from services.auth_service import create_access_token, hash_password, load_admin_with_hospital, serialize_admin
from services.email_service import send_email
from services.errors import APIError
from services.legal_service import get_active_legal_document, record_legal_acceptance
from services.token_service import create_email_verification_token
from services.validation import normalize_phone_number, validate_email

VERIFICATION_STATUSES = {
    "active",
    "pending",
    "under_review",
    "additional_info_required",
    "verified",
    "rejected",
    "suspended",
}

RESTRICTED_HOSPITAL_STATUSES = {"suspended", "rejected"}

ALLOWED_DOCUMENT_TYPES = {
    "registration_certificate",
    "operating_licence",
    "legal_entity_certificate",
    "authorisation_letter",
    "supporting_document",
}

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
_EXT_TO_MIME = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}

_DATE_REGEX = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SAFE_NAME_REGEX = re.compile(r"[^A-Za-z0-9._-]+")
logger = logging.getLogger(__name__)


def _storage_root():
    if has_app_context() and current_app.config.get("PRIVATE_STORAGE_DIR"):
        return Path(current_app.config["PRIVATE_STORAGE_DIR"]).resolve()
    return Path(Config.PRIVATE_STORAGE_DIR).resolve()


def _max_doc_bytes():
    if has_app_context() and current_app.config.get("MAX_DOCUMENT_BYTES"):
        return int(current_app.config["MAX_DOCUMENT_BYTES"])
    return int(Config.MAX_DOCUMENT_BYTES)


def validate_password_strength(password):
    """Require min 8 chars, upper, lower, digit, and special character (max 128)."""
    if not password or len(password) < 8:
        raise APIError("Password must be at least 8 characters long.", 400)
    if len(password) > 128:
        raise APIError("Password must not exceed 128 characters.", 400)
    if not (
        re.search(r"[A-Z]", password)
        and re.search(r"[a-z]", password)
        and re.search(r"\d", password)
        and re.search(r"[^A-Za-z0-9]", password)
    ):
        raise APIError(
            "Password must include uppercase, lowercase, a number, and a special character.",
            400,
        )


def _detect_file_signature(file_bytes, ext):
    """Verify actual magic bytes match declared extension (.pdf, .jpg/.jpeg, .png)."""
    if ext == ".pdf":
        return file_bytes.startswith(b"%PDF-")
    if ext in {".jpg", ".jpeg"}:
        return file_bytes.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return file_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    return False


def _clean_date(value, field_name):
    if value is None or str(value).strip() == "":
        return None
    s = str(value).strip()
    if not _DATE_REGEX.match(s):
        raise APIError(f"Invalid date format for '{field_name}'. Use YYYY-MM-DD.", 400)
    return s


def register_hospital(data, ip_address=None):
    """Register a new hospital + Hospital Admin account atomically (starts unverified & pending)."""
    official_name = str(data.get("hospital_name") or "").strip()[:200]
    representative_name = str(data.get("full_name") or "").strip()[:120]
    if not official_name:
        raise APIError("Hospital official name is required.", 400)
    if not representative_name:
        raise APIError("Representative full name is required.", 400)

    email = validate_email(data.get("email"))
    if len(email) > 190:
        raise APIError("Email address must not exceed 190 characters.", 400)
    mobile_number = normalize_phone_number(str(data.get("mobile_number") or ""))

    # Optional extended Hospital Information & Representative fields (reuses hospital_profiles)
    hospital_type = str(data.get("hospital_type") or "").strip()[:100] or None
    registration_number = str(data.get("registration_number") or "").strip()[:120] or None
    registered_address = str(data.get("address") or data.get("registered_address") or "").strip()[:500] or None
    city = str(data.get("city") or "").strip()[:100] or None
    state = str(data.get("state") or "").strip()[:100] or None
    pin_code = str(data.get("pin_code") or "").strip()[:15] or None
    representative_designation = str(data.get("representative_designation") or "").strip()[:100] or None
    raw_rep_email = str(data.get("representative_email") or "").strip()
    representative_email = validate_email(raw_rep_email) if raw_rep_email else email
    if len(representative_email) > 190:
        raise APIError("Representative email address must not exceed 190 characters.", 400)
    raw_rep_phone = str(data.get("representative_phone") or "").strip()
    representative_phone = normalize_phone_number(raw_rep_phone) if raw_rep_phone else mobile_number

    password = data.get("password") if isinstance(data.get("password"), str) else ""
    confirm_password = data.get("confirm_password") if isinstance(data.get("confirm_password"), str) else ""
    if password != confirm_password:
        raise APIError("Password and confirm password do not match.", 400)
    validate_password_strength(password)

    if not data.get("accepted_terms"):
        raise APIError("You must accept the Terms of Service to register.", 400)
    if not data.get("accepted_privacy"):
        raise APIError("You must accept the Privacy Policy to register.", 400)

    terms_doc = get_active_legal_document("terms_of_service")
    privacy_doc = get_active_legal_document("privacy_policy")
    pw_hash = hash_password(password)

    try:
        with db_cursor(commit=True) as cur:
            cur.execute("SELECT id FROM hospitals WHERE official_email = %s", (email,))
            if cur.fetchone():
                raise APIError("A hospital with this email address is already registered.", 409)
            cur.execute("SELECT id FROM admins WHERE email = %s", (email,))
            if cur.fetchone():
                raise APIError("An account with this email address already exists.", 409)

            cur.execute(
                """
                INSERT INTO hospitals (official_name, official_email, contact_number, verification_status, is_active)
                VALUES (%s, %s, %s, 'active', TRUE)
                """,
                (official_name, email, mobile_number),
            )
            hospital_id = cur.lastrowid

            cur.execute(
                """
                INSERT INTO hospital_profiles (
                    hospital_id, hospital_type, registration_number,
                    registered_address, city, state, pin_code,
                    representative_name, representative_designation,
                    representative_email, representative_phone
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    hospital_id,
                    hospital_type,
                    registration_number,
                    registered_address,
                    city,
                    state,
                    pin_code,
                    representative_name,
                    representative_designation,
                    representative_email,
                    representative_phone,
                ),
            )

            cur.execute(
                """
                INSERT INTO admins
                    (hospital_id, full_name, email, mobile_number, password_hash, role, is_active, email_verified, token_version)
                VALUES (%s, %s, %s, %s, %s, 'admin', TRUE, FALSE, 1)
                """,
                (hospital_id, representative_name, email, mobile_number, pw_hash),
            )
            user_id = cur.lastrowid

            cur.execute(
                """
                INSERT INTO hospital_verifications (hospital_id, previous_status, new_status, reason, changed_by)
                VALUES (%s, NULL, 'active', 'Hospital registered via self-service onboarding (no manual approval required)', %s)
                """,
                (hospital_id, user_id),
            )

            record_legal_acceptance(cur, user_id, hospital_id, "terms_of_service", terms_doc["version"], ip_address)
            record_legal_acceptance(cur, user_id, hospital_id, "privacy_policy", privacy_doc["version"], ip_address)
            raw_token, _ = create_email_verification_token(user_id, cursor=cur)
    except IntegrityError as exc:
        logger.warning("Hospital registration IntegrityError (errno=%s): %s", exc.errno, exc.msg)
        raise APIError("A hospital or account with this email already exists.", 409) from exc

    app_base_url = (
        str(current_app.config.get("APP_BASE_URL", Config.APP_BASE_URL)).rstrip("/")
        if has_app_context()
        else Config.APP_BASE_URL
    )
    verify_url = f"{app_base_url}/verify-email?token={raw_token}"
    email_result = send_email(
        to_email=email,
        subject="Verify your Hospivexa hospital account email",
        body_text=(
            f"Hello {representative_name},\n\n"
            f"Thank you for registering {official_name} on Hospivexa.\n"
            f"Verify your email address using this single-use link:\n{verify_url}\n\n"
            "Note: Please verify your email address to activate your self-service hospital workspace, "
            "then complete your hospital profile and upload applicable registration documents for record-keeping."
        ),
        category="email_verification",
    )

    user = load_admin_with_hospital(user_id)
    hospital = get_hospital_detail(hospital_id)
    token = create_access_token(user)
    captured = bool(email_result.get("captured_locally"))
    if email_result.get("sent"):
        email_notice = "Verification email sent. Please check your inbox."
    elif captured:
        email_notice = (
            "LOCAL EMAIL PREVIEW: SMTP is not configured, so no real email was sent. "
            "Open the Local Email Preview mailbox to inspect your verification link."
        )
    else:
        email_notice = (
            "SMTP email delivery is not configured on this server. "
            "No verification email has been sent; configure SMTP to enable email verification links."
        )

    return {
        "access_token": token,
        "admin": serialize_admin(user),
        "hospital": hospital,
        "email_verification_required": True,
        "email_sent": bool(email_result.get("sent")),
        "email_captured_locally": captured,
        "email_mode": email_result.get("mode", "unavailable"),
        "email_notice": email_notice,
    }


def compute_onboarding_readiness(hospital):
    """Compute honest self-service 5-step onboarding checklist strictly from DB records."""
    prof = hospital.get("profile") or {}
    docs = hospital.get("documents") or []
    email_verified = bool(hospital.get("has_verified_email"))
    profile_completed = all(
        bool(str(v or "").strip())
        for v in (
            hospital.get("official_name"),
            prof.get("hospital_type"),
            hospital.get("official_email"),
            hospital.get("contact_number"),
            prof.get("registered_address"),
            prof.get("city"),
            prof.get("state"),
        )
    )
    representative_completed = all(
        bool(str(v or "").strip())
        for v in (
            prof.get("representative_name"),
            prof.get("representative_designation"),
            prof.get("representative_email"),
            prof.get("representative_phone"),
        )
    )
    documents_uploaded = len(docs) > 0
    documents_not_applicable = bool(prof.get("documents_not_applicable"))
    documents_completed = documents_uploaded or documents_not_applicable
    restricted = (
        not bool(hospital.get("is_active", True))
        or hospital.get("verification_status") in RESTRICTED_HOSPITAL_STATUSES
    )
    workspace_active = bool(not restricted and email_verified)
    all_steps_complete = bool(
        email_verified and profile_completed and representative_completed and documents_completed and not restricted
    )
    missing_steps = []
    if not email_verified:
        missing_steps.append("email_verification")
    if not profile_completed:
        missing_steps.append("hospital_profile")
    if not representative_completed:
        missing_steps.append("authorized_representative")
    if not documents_completed:
        missing_steps.append("registration_documents")

    return {
        "email_verified": email_verified,
        "profile_completed": profile_completed,
        "representative_completed": representative_completed,
        "documents_uploaded": documents_uploaded,
        "documents_not_applicable": documents_not_applicable,
        "documents_completed": documents_completed,
        "document_count": len(docs),
        "workspace_active": workspace_active,
        "all_steps_complete": all_steps_complete,
        "missing_steps": missing_steps,
        "is_restricted": restricted,
        "onboarding_completed_at": hospital.get("onboarding_completed_at"),
    }


def evaluate_and_activate_hospital(hospital_id):
    """Automatically activate an eligible hospital workspace without manual Platform Admin approval.

    Never overrides 'suspended' or 'rejected' safety states.
    """
    if not hospital_id:
        return None
    hospital = get_hospital_detail(int(hospital_id))
    status = hospital.get("verification_status")
    if status in RESTRICTED_HOSPITAL_STATUSES or not hospital.get("is_active", True):
        return hospital

    readiness = hospital["onboarding"]
    updates = []
    params = []
    should_log = False

    if status in {"pending", "under_review", "additional_info_required"}:
        updates.append("verification_status = 'active'")
        should_log = True
    if readiness["all_steps_complete"] and not hospital.get("onboarding_completed_at"):
        updates.append("onboarding_completed_at = UTC_TIMESTAMP()")

    if updates:
        params.append(int(hospital_id))
        with db_cursor(commit=True) as cur:
            cur.execute(
                f"UPDATE hospitals SET {', '.join(updates)} WHERE id = %s",
                tuple(params),
            )
            if should_log:
                cur.execute(
                    """
                    INSERT INTO hospital_verifications (hospital_id, previous_status, new_status, reason, changed_by)
                    VALUES (%s, %s, 'active', 'Workspace activated automatically via self-service onboarding', NULL)
                    """,
                    (int(hospital_id), status),
                )
        hospital = get_hospital_detail(int(hospital_id))
    return hospital


def get_hospital_detail(hospital_id):
    """Fetch hospital identity, profile, document metadata, onboarding checklist, and history."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, official_name, official_email, contact_number, verification_status,
                   is_active, rejection_reason, review_notes, reviewed_by, reviewed_at,
                   onboarding_completed_at, created_at, updated_at
            FROM hospitals
            WHERE id = %s
            """,
            (hospital_id,),
        )
        hospital = cur.fetchone()
        if not hospital:
            raise APIError("Hospital not found.", 404)

        cur.execute("SELECT * FROM hospital_profiles WHERE hospital_id = %s", (hospital_id,))
        hospital["profile"] = cur.fetchone() or {}

        cur.execute(
            """
            SELECT id, hospital_id, document_type, original_filename, mime_type,
                   file_size_bytes, uploaded_by, created_at, updated_at
            FROM hospital_documents
            WHERE hospital_id = %s
            ORDER BY id DESC
            """,
            (hospital_id,),
        )
        hospital["documents"] = cur.fetchall()

        cur.execute(
            """
            SELECT hv.id, hv.previous_status, hv.new_status, hv.reason, hv.created_at,
                   a.full_name AS reviewer_name
            FROM hospital_verifications hv
            LEFT JOIN admins a ON hv.changed_by = a.id
            WHERE hv.hospital_id = %s
            ORDER BY hv.id DESC
            LIMIT 30
            """,
            (hospital_id,),
        )
        hospital["verification_history"] = cur.fetchall()

        cur.execute(
            """
            SELECT id, user_id, document_type, document_version, accepted_at
            FROM legal_acceptances
            WHERE hospital_id = %s
            ORDER BY id DESC
            """,
            (hospital_id,),
        )
        hospital["legal_acceptances"] = cur.fetchall()

        cur.execute(
            "SELECT COUNT(*) AS cnt FROM admins WHERE hospital_id = %s AND email_verified = TRUE",
            (hospital_id,),
        )
        hospital["has_verified_email"] = (cur.fetchone() or {}).get("cnt", 0) > 0

    hospital["onboarding"] = compute_onboarding_readiness(hospital)
    return hospital


def update_hospital_profile(hospital_id, data):
    """Save or update hospital onboarding profile Sections A, B, C, and D."""
    existing = get_hospital_detail(hospital_id)
    prof = existing["profile"]

    official_name = (data.get("official_name") or existing["official_name"]).strip()[:200]
    official_email = validate_email(data.get("official_email") or existing["official_email"])
    contact_number = (
        normalize_phone_number(data["contact_number"])
        if data.get("contact_number")
        else existing["contact_number"]
    )
    year_raw = data.get("year_established", prof.get("year_established"))
    year_est = None
    if year_raw is not None and str(year_raw).strip() != "":
        try:
            year_est = int(year_raw)
        except (TypeError, ValueError) as exc:
            raise APIError("Year established must be a valid integer year.", 400) from exc
        if year_est < 1800 or year_est > 2100:
            raise APIError("Year established must be between 1800 and 2100.", 400)

    issue_date = _clean_date(data.get("issue_date", prof.get("issue_date")), "issue_date")
    expiry_date = _clean_date(data.get("expiry_date", prof.get("expiry_date")), "expiry_date")
    if issue_date and expiry_date and expiry_date < issue_date:
        raise APIError("Expiry date cannot be earlier than issue date.", 400)

    rep_email_raw = data.get("representative_email", prof.get("representative_email"))
    rep_email = validate_email(rep_email_raw) if rep_email_raw else None
    rep_phone_raw = data.get("representative_phone", prof.get("representative_phone"))
    rep_phone = normalize_phone_number(rep_phone_raw) if rep_phone_raw else None
    rep_authorized = bool(data.get("representative_authorized", prof.get("representative_authorized")))
    docs_not_applicable = bool(data.get("documents_not_applicable", prof.get("documents_not_applicable", False)))

    submit_for_review = bool(data.get("submit_for_review", False))
    if submit_for_review:
        required_pairs = [
            (official_name, "official_name"),
            (data.get("hospital_type", prof.get("hospital_type")), "hospital_type"),
            (official_email, "official_email"),
            (contact_number, "contact_number"),
            (data.get("registered_address", prof.get("registered_address")), "registered_address"),
            (data.get("city", prof.get("city")), "city"),
            (data.get("state", prof.get("state")), "state"),
            (data.get("representative_name", prof.get("representative_name")), "representative_name"),
            (data.get("representative_designation", prof.get("representative_designation")), "representative_designation"),
            (rep_email, "representative_email"),
            (rep_phone, "representative_phone"),
        ]
        missing = [label for val, label in required_pairs if not (val and str(val).strip())]
        if missing:
            raise APIError(
                f"Please complete required profile field(s) before saving: {', '.join(missing)}",
                400,
                {"missing_fields": missing},
            )

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE hospitals
            SET official_name = %s,
                official_email = %s,
                contact_number = %s
            WHERE id = %s
            """,
            (official_name, official_email, contact_number, hospital_id),
        )
        cur.execute(
            """
            INSERT INTO hospital_profiles (
                hospital_id, hospital_type, year_established, website,
                legal_entity_name, entity_type, registration_number,
                registration_authority, registration_state, issue_date, expiry_date, gstin,
                registered_address, operating_address, city, state, pin_code, country,
                representative_name, representative_designation, representative_email,
                representative_phone, representative_authorized, documents_not_applicable, submitted_at
            ) VALUES (
                %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, IF(%s, UTC_TIMESTAMP(), NULL)
            )
            ON DUPLICATE KEY UPDATE
                hospital_type = VALUES(hospital_type),
                year_established = VALUES(year_established),
                website = VALUES(website),
                legal_entity_name = VALUES(legal_entity_name),
                entity_type = VALUES(entity_type),
                registration_number = VALUES(registration_number),
                registration_authority = VALUES(registration_authority),
                registration_state = VALUES(registration_state),
                issue_date = VALUES(issue_date),
                expiry_date = VALUES(expiry_date),
                gstin = VALUES(gstin),
                registered_address = VALUES(registered_address),
                operating_address = VALUES(operating_address),
                city = VALUES(city),
                state = VALUES(state),
                pin_code = VALUES(pin_code),
                country = VALUES(country),
                representative_name = VALUES(representative_name),
                representative_designation = VALUES(representative_designation),
                representative_email = VALUES(representative_email),
                representative_phone = VALUES(representative_phone),
                representative_authorized = VALUES(representative_authorized),
                documents_not_applicable = VALUES(documents_not_applicable),
                submitted_at = IF(%s, UTC_TIMESTAMP(), submitted_at)
            """,
            (
                hospital_id,
                (data.get("hospital_type", prof.get("hospital_type")) or "").strip()[:100] or None,
                year_est,
                (data.get("website", prof.get("website")) or "").strip()[:255] or None,
                (data.get("legal_entity_name", prof.get("legal_entity_name")) or "").strip()[:200] or None,
                (data.get("entity_type", prof.get("entity_type")) or "").strip()[:100] or None,
                (data.get("registration_number", prof.get("registration_number")) or "").strip()[:120] or None,
                (data.get("registration_authority", prof.get("registration_authority")) or "").strip()[:160] or None,
                (data.get("registration_state", prof.get("registration_state")) or "").strip()[:100] or None,
                issue_date,
                expiry_date,
                (data.get("gstin", prof.get("gstin")) or "").strip()[:20] or None,
                (data.get("registered_address", prof.get("registered_address")) or "").strip()[:500] or None,
                (data.get("operating_address", prof.get("operating_address")) or "").strip()[:500] or None,
                (data.get("city", prof.get("city")) or "").strip()[:100] or None,
                (data.get("state", prof.get("state")) or "").strip()[:100] or None,
                (data.get("pin_code", prof.get("pin_code")) or "").strip()[:15] or None,
                (data.get("country", prof.get("country")) or "India").strip()[:80],
                (data.get("representative_name", prof.get("representative_name")) or "").strip()[:120] or None,
                (data.get("representative_designation", prof.get("representative_designation")) or "").strip()[:100] or None,
                rep_email,
                rep_phone,
                rep_authorized,
                docs_not_applicable,
                submit_for_review,
                submit_for_review,
            ),
        )

    return evaluate_and_activate_hospital(hospital_id)


def save_hospital_document(hospital_id, uploaded_by, document_type, raw_filename, file_bytes):
    """Validate and store a verification document inside private non-public storage."""
    doc_type = (document_type or "").strip().lower()
    if doc_type not in ALLOWED_DOCUMENT_TYPES:
        raise APIError(
            f"Invalid document_type. Allowed: {', '.join(sorted(ALLOWED_DOCUMENT_TYPES))}.",
            400,
        )
    if not file_bytes:
        raise APIError("Uploaded file is empty.", 400)
    if len(file_bytes) > _max_doc_bytes():
        raise APIError(f"File exceeds maximum size limit ({_max_doc_bytes() // (1024 * 1024)} MB).", 400)

    ext = Path(raw_filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise APIError("Only PDF, JPG, JPEG, and PNG files are allowed.", 400)
    if not _detect_file_signature(file_bytes, ext):
        raise APIError("File content does not match the declared file type (possible invalid or renamed file).", 400)

    safe_original = _SAFE_NAME_REGEX.sub("_", Path(raw_filename or "document").name)[:200] or f"document{ext}"
    stored_filename = f"{uuid.uuid4().hex}{ext}"
    checksum = hashlib.sha256(file_bytes).hexdigest()
    mime_type = _EXT_TO_MIME[ext]

    root = _storage_root() / "hospital_documents" / str(int(hospital_id))
    root.mkdir(parents=True, exist_ok=True)
    target_path = (root / stored_filename).resolve()
    if not str(target_path).startswith(str(_storage_root())):
        raise APIError("Invalid storage path.", 400)

    target_path.write_bytes(file_bytes)
    rel_path = f"hospital_documents/{int(hospital_id)}/{stored_filename}"

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO hospital_documents
                (hospital_id, document_type, original_filename, stored_filename,
                 storage_path, mime_type, file_size_bytes, sha256_checksum, uploaded_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                hospital_id,
                doc_type,
                safe_original,
                stored_filename,
                rel_path,
                mime_type,
                len(file_bytes),
                checksum,
                uploaded_by,
            ),
        )
        doc_id = cur.lastrowid

    evaluate_and_activate_hospital(hospital_id)

    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, hospital_id, document_type, original_filename, mime_type,
                   file_size_bytes, uploaded_by, created_at
            FROM hospital_documents
            WHERE id = %s
            """,
            (doc_id,),
        )
        return cur.fetchone()


def list_hospital_documents(hospital_id):
    """List private document metadata strictly scoped to hospital_id."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, hospital_id, document_type, original_filename, mime_type,
                   file_size_bytes, uploaded_by, created_at, updated_at
            FROM hospital_documents
            WHERE hospital_id = %s
            ORDER BY id DESC
            """,
            (int(hospital_id),),
        )
        return cur.fetchall()


def _validate_and_store_doc_bytes(hospital_id, raw_filename, file_bytes):
    if not file_bytes:
        raise APIError("Uploaded file is empty.", 400)
    if len(file_bytes) > _max_doc_bytes():
        raise APIError(f"File exceeds maximum size limit ({_max_doc_bytes() // (1024 * 1024)} MB).", 400)

    ext = Path(raw_filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise APIError("Only PDF, JPG, JPEG, and PNG files are allowed.", 400)
    if not _detect_file_signature(file_bytes, ext):
        raise APIError("File content does not match the declared file type (possible invalid or renamed file).", 400)

    safe_original = _SAFE_NAME_REGEX.sub("_", Path(raw_filename or "document").name)[:200] or f"document{ext}"
    stored_filename = f"{uuid.uuid4().hex}{ext}"
    checksum = hashlib.sha256(file_bytes).hexdigest()
    mime_type = _EXT_TO_MIME[ext]

    storage_root = _storage_root()
    root = storage_root / "hospital_documents" / str(int(hospital_id))
    root.mkdir(parents=True, exist_ok=True)
    target_path = (root / stored_filename).resolve()
    if not str(target_path).startswith(str(storage_root)):
        raise APIError("Invalid storage path.", 400)

    target_path.write_bytes(file_bytes)
    rel_path = f"hospital_documents/{int(hospital_id)}/{stored_filename}"
    return {
        "safe_original": safe_original,
        "stored_filename": stored_filename,
        "rel_path": rel_path,
        "target_path": target_path,
        "mime_type": mime_type,
        "size_bytes": len(file_bytes),
        "checksum": checksum,
    }


def replace_hospital_document(hospital_id, doc_id, uploaded_by, raw_filename, file_bytes, document_type=None):
    """Replace an existing document belonging strictly to hospital_id atomically."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, hospital_id, document_type, storage_path
            FROM hospital_documents
            WHERE id = %s AND hospital_id = %s
            """,
            (int(doc_id), int(hospital_id)),
        )
        existing = cur.fetchone()
    if not existing:
        raise APIError("Document not found.", 404)

    doc_type = (document_type or existing["document_type"]).strip().lower()
    if doc_type not in ALLOWED_DOCUMENT_TYPES:
        raise APIError(
            f"Invalid document_type. Allowed: {', '.join(sorted(ALLOWED_DOCUMENT_TYPES))}.",
            400,
        )

    stored = _validate_and_store_doc_bytes(hospital_id, raw_filename, file_bytes)
    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                UPDATE hospital_documents
                SET document_type = %s,
                    original_filename = %s,
                    stored_filename = %s,
                    storage_path = %s,
                    mime_type = %s,
                    file_size_bytes = %s,
                    sha256_checksum = %s,
                    uploaded_by = %s
                WHERE id = %s AND hospital_id = %s
                """,
                (
                    doc_type,
                    stored["safe_original"],
                    stored["stored_filename"],
                    stored["rel_path"],
                    stored["mime_type"],
                    stored["size_bytes"],
                    stored["checksum"],
                    uploaded_by,
                    int(doc_id),
                    int(hospital_id),
                ),
            )
    except Exception:
        try:
            stored["target_path"].unlink(missing_ok=True)
        except OSError:
            pass
        raise

    # Best-effort cleanup of old private file after DB commit
    try:
        storage_root = _storage_root()
        old_path = (storage_root / existing["storage_path"]).resolve()
        if str(old_path).startswith(str(storage_root)) and old_path.is_file():
            old_path.unlink()
    except OSError:
        logger.warning("Could not remove replaced private document file for doc_id=%s", doc_id)

    evaluate_and_activate_hospital(hospital_id)

    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, hospital_id, document_type, original_filename, mime_type,
                   file_size_bytes, uploaded_by, created_at, updated_at
            FROM hospital_documents
            WHERE id = %s AND hospital_id = %s
            """,
            (int(doc_id), int(hospital_id)),
        )
        return cur.fetchone()


def get_hospital_document_file(hospital_id, doc_id):
    """Fetch private document metadata and verify safe disk path strictly inside hospital_id."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, hospital_id, document_type, original_filename, stored_filename,
                   storage_path, mime_type, file_size_bytes
            FROM hospital_documents
            WHERE id = %s AND hospital_id = %s
            """,
            (doc_id, hospital_id),
        )
        doc = cur.fetchone()
    if not doc:
        raise APIError("Document not found.", 404)

    storage_root = _storage_root()
    file_path = (storage_root / doc["storage_path"]).resolve()
    if not str(file_path).startswith(str(storage_root)) or not file_path.is_file():
        raise APIError("Stored document file is unavailable.", 404)
    return doc, file_path


def list_hospitals_for_platform(status=None, search=None):
    """List hospitals and aggregate verification stats for Platform Admin (NO patient records)."""
    where_clauses = []
    params = []
    if status:
        st = status.strip().lower()
        if st not in VERIFICATION_STATUSES:
            raise APIError("Invalid verification status filter.", 400)
        where_clauses.append("h.verification_status = %s")
        params.append(st)
    if search:
        like = f"%{search.strip()}%"
        where_clauses.append("(h.official_name LIKE %s OR h.official_email LIKE %s)")
        params.extend([like, like])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    with db_cursor() as cur:
        cur.execute(
            f"""
            SELECT h.id, h.official_name, h.official_email, h.contact_number,
                   h.verification_status, h.is_active, h.rejection_reason,
                   h.reviewed_at, h.onboarding_completed_at, h.created_at,
                   hp.hospital_type, hp.city, hp.state, hp.registration_number,
                   hp.documents_not_applicable, hp.submitted_at,
                   (SELECT COUNT(*) FROM hospital_documents d WHERE d.hospital_id = h.id) AS document_count,
                   (SELECT COUNT(*) FROM admins a WHERE a.hospital_id = h.id) AS staff_count,
                   (SELECT COUNT(*) FROM admins a WHERE a.hospital_id = h.id AND a.email_verified = TRUE) AS verified_admin_count
            FROM hospitals h
            LEFT JOIN hospital_profiles hp ON hp.hospital_id = h.id
            {where_sql}
            ORDER BY h.id DESC
            """,
            tuple(params),
        )
        hospitals = cur.fetchall()

        cur.execute(
            "SELECT verification_status, COUNT(*) AS cnt FROM hospitals GROUP BY verification_status"
        )
        counts = {r["verification_status"]: int(r["cnt"]) for r in cur.fetchall()}

    return {"hospitals": hospitals, "status_counts": counts}


def update_hospital_verification_status(hospital_id, reviewer_id, new_status, reason=None, review_notes=None):
    """Deliberate Platform Admin verification transition with full audit history."""
    st = (new_status or "").strip().lower()
    if st not in VERIFICATION_STATUSES:
        raise APIError(
            f"Invalid verification status. Allowed: {', '.join(sorted(VERIFICATION_STATUSES))}.",
            400,
        )

    clean_reason = (reason or "").strip()[:1000] or None
    clean_notes = (review_notes or "").strip()[:1000] or None
    if st in {"rejected", "additional_info_required", "suspended"} and not clean_reason:
        raise APIError(f"A reason is required when setting status to '{st}'.", 400)

    current = get_hospital_detail(hospital_id)
    prev_status = current["verification_status"]
    is_active = False if st in {"rejected", "suspended"} else True

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE hospitals
            SET verification_status = %s,
                is_active = %s,
                rejection_reason = IF(%s IN ('rejected', 'additional_info_required', 'suspended'), %s, NULL),
                review_notes = COALESCE(%s, review_notes),
                reviewed_by = %s,
                reviewed_at = UTC_TIMESTAMP()
            WHERE id = %s
            """,
            (st, is_active, st, clean_reason, clean_notes, reviewer_id, hospital_id),
        )
        cur.execute(
            """
            INSERT INTO hospital_verifications (hospital_id, previous_status, new_status, reason, changed_by)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (hospital_id, prev_status, st, clean_reason or f"Status updated to {st}", reviewer_id),
        )
    return get_hospital_detail(hospital_id)
