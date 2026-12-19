import csv
import io
from mysql.connector import IntegrityError
from database.db import db_cursor
from services.errors import APIError
from services.validation import normalize_phone_number

ALLOWED_CONSENT_STATUSES = {"opted_in", "opted_out", "pending"}
DEFAULT_CONSENT_STATUS = "pending"
MAX_CSV_ROWS = 5000


def validate_consent_status(status_value, default=DEFAULT_CONSENT_STATUS):
    """Validate consent status against allowed values (defaults to 'pending' for safety)."""
    raw = "" if status_value is None else str(status_value).strip().lower()
    status = raw or default
    if status not in ALLOWED_CONSENT_STATUSES:
        raise APIError(
            f"Invalid consent_status '{status}'. Must be one of: {', '.join(sorted(ALLOWED_CONSENT_STATUSES))}.",
            400,
        )
    return status


def log_consent_change(cur, patient_id, previous_status, new_status, source, reason=None, changed_by=None, hospital_id=None):
    """Record a consent state transition in consent_audit_logs."""
    cur.execute(
        """
        INSERT INTO consent_audit_logs
            (hospital_id, patient_id, previous_status, new_status, source, reason, changed_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (hospital_id, patient_id, previous_status, new_status, source, reason, changed_by),
    )


def list_patients(hospital_id, search=None, department=None, consent_status=None, page=1, limit=25, offset=0, include_deleted=False):
    """Query paginated patient contacts strictly scoped to hospital_id."""
    where_clauses = ["hospital_id = %s"]
    params = [hospital_id]

    if not include_deleted:
        where_clauses.append("deleted_at IS NULL")

    if search:
        like_term = f"%{search.strip()}%"
        where_clauses.append(
            "(full_name LIKE %s OR phone_number LIKE %s OR patient_code LIKE %s OR tags LIKE %s)"
        )
        params.extend([like_term, like_term, like_term, like_term])

    if department:
        where_clauses.append("department = %s")
        params.append(department.strip())

    if consent_status:
        status = validate_consent_status(consent_status)
        where_clauses.append("consent_status = %s")
        params.append(status)

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    with db_cursor() as cur:
        cur.execute(f"SELECT COUNT(*) AS total FROM patients {where_sql}", tuple(params))
        total = cur.fetchone()["total"]

        cur.execute(
            f"""
            SELECT id, patient_code, full_name, phone_number, preferred_language,
                   department, tags, consent_status, consent_updated_at,
                   opt_out_reason, notes, deleted_at, created_at, updated_at
            FROM patients
            {where_sql}
            ORDER BY id DESC
            LIMIT %s OFFSET %s
            """,
            tuple(params + [limit, offset]),
        )
        rows = cur.fetchall()

        cur.execute(
            """
            SELECT DISTINCT department FROM patients
            WHERE hospital_id = %s AND deleted_at IS NULL AND department IS NOT NULL AND department != ''
            ORDER BY department ASC
            """,
            (hospital_id,),
        )
        departments = [r["department"] for r in cur.fetchall()]

    total_pages = max(1, (total + limit - 1) // limit)
    return {
        "patients": rows,
        "departments": departments,
        "pagination": {
            "page": page,
            "limit": limit,
            "total": total,
            "total_pages": total_pages,
        },
    }


def create_patient(hospital_id, data, admin_id, actor_role="admin"):
    """Create a single patient contact with normalized phone number and consent log."""
    full_name = data["full_name"].strip()
    if not full_name:
        raise APIError("full_name cannot be empty.", 400)
    phone_number = normalize_phone_number(data["phone_number"])
    patient_code = (data.get("patient_code") or "").strip() or None
    preferred_language = (data.get("preferred_language") or "en").strip()[:20]
    department = (data.get("department") or "").strip()[:100] or None
    tags = (data.get("tags") or "").strip()[:255] or None
    consent_status = validate_consent_status(data.get("consent_status"), default=DEFAULT_CONSENT_STATUS)
    if actor_role not in {"super_admin", "admin"} and consent_status == "opted_in":
        raise APIError("Only Super Admin or Hospital Admin can set patient consent to opted_in.", 403)
    opt_out_reason = (data.get("opt_out_reason") or "").strip()[:255] or None
    notes = (data.get("notes") or "").strip()[:500] or None

    with db_cursor() as cur:
        cur.execute(
            "SELECT id, deleted_at FROM patients WHERE hospital_id = %s AND phone_number = %s",
            (hospital_id, phone_number),
        )
        dup = cur.fetchone()
        if dup:
            if dup["deleted_at"] is not None:
                raise APIError(
                    "A soft-deleted patient contact with this phone number exists. Restore it instead.",
                    409,
                )
            raise APIError("A patient contact with this phone number already exists.", 409)
        if patient_code:
            cur.execute(
                "SELECT id FROM patients WHERE hospital_id = %s AND patient_code = %s",
                (hospital_id, patient_code),
            )
            if cur.fetchone():
                raise APIError("A patient contact with this patient_code already exists.", 409)

    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                INSERT INTO patients
                    (hospital_id, patient_code, full_name, phone_number, preferred_language,
                     department, tags, consent_status, opt_out_reason, notes, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    hospital_id,
                    patient_code,
                    full_name,
                    phone_number,
                    preferred_language,
                    department,
                    tags,
                    consent_status,
                    opt_out_reason,
                    notes,
                    admin_id,
                ),
            )
            patient_id = cur.lastrowid
            log_consent_change(
                cur,
                patient_id=patient_id,
                previous_status=None,
                new_status=consent_status,
                source="admin_ui",
                reason=opt_out_reason or "Contact created",
                changed_by=admin_id,
                hospital_id=hospital_id,
            )
    except IntegrityError as exc:
        raise APIError("A patient contact with this phone number or patient_code already exists.", 409) from exc

    return get_patient_by_id(hospital_id, patient_id)


def get_patient_by_id(hospital_id, patient_id, include_deleted=False):
    """Fetch a patient contact and its consent audit history strictly within hospital_id."""
    sql = "SELECT * FROM patients WHERE id = %s AND hospital_id = %s"
    if not include_deleted:
        sql += " AND deleted_at IS NULL"

    with db_cursor() as cur:
        cur.execute(sql, (patient_id, hospital_id))
        patient = cur.fetchone()
        if not patient:
            raise APIError("Patient contact not found.", 404)

        cur.execute(
            """
            SELECT id, previous_status, new_status, source, reason, changed_by, created_at
            FROM consent_audit_logs
            WHERE patient_id = %s AND hospital_id = %s
            ORDER BY id DESC
            LIMIT 50
            """,
            (patient_id, hospital_id),
        )
        patient["consent_history"] = cur.fetchall()
    return patient


def update_patient(hospital_id, patient_id, data, admin_id, actor_role="admin"):
    """Update a patient contact and log consent transitions if changed."""
    existing = get_patient_by_id(hospital_id, patient_id)

    full_name = (data.get("full_name") if data.get("full_name") is not None else existing["full_name"]).strip()
    if not full_name:
        raise APIError("full_name cannot be empty.", 400)

    phone_number = (
        normalize_phone_number(data["phone_number"])
        if data.get("phone_number") is not None
        else existing["phone_number"]
    )
    patient_code = (
        (data.get("patient_code") or "").strip() or None
        if "patient_code" in data
        else existing["patient_code"]
    )
    preferred_language = (
        (data.get("preferred_language") or "en").strip()[:20]
        if "preferred_language" in data
        else existing["preferred_language"]
    )
    department = (
        (data.get("department") or "").strip()[:100] or None
        if "department" in data
        else existing["department"]
    )
    tags = (data.get("tags") or "").strip()[:255] or None if "tags" in data else existing["tags"]
    notes = (data.get("notes") or "").strip()[:500] or None if "notes" in data else existing["notes"]

    new_consent = (
        validate_consent_status(data["consent_status"])
        if data.get("consent_status") is not None
        else existing["consent_status"]
    )
    consent_changed = new_consent != existing["consent_status"]
    if consent_changed and actor_role not in {"super_admin", "admin"} and new_consent == "opted_in":
        raise APIError("Only Super Admin or Hospital Admin can opt a patient back in.", 403)

    opt_out_reason = (
        (data.get("opt_out_reason") or "").strip()[:255] or None
        if "opt_out_reason" in data
        else existing["opt_out_reason"]
    )

    with db_cursor() as cur:
        cur.execute(
            "SELECT id FROM patients WHERE hospital_id = %s AND phone_number = %s AND id != %s",
            (hospital_id, phone_number, patient_id),
        )
        if cur.fetchone():
            raise APIError("Another patient already uses this phone number.", 409)
        if patient_code:
            cur.execute(
                "SELECT id FROM patients WHERE hospital_id = %s AND patient_code = %s AND id != %s",
                (hospital_id, patient_code, patient_id),
            )
            if cur.fetchone():
                raise APIError("Another patient already uses this patient_code.", 409)

    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                UPDATE patients
                SET patient_code = %s,
                    full_name = %s,
                    phone_number = %s,
                    preferred_language = %s,
                    department = %s,
                    tags = %s,
                    consent_status = %s,
                    consent_updated_at = IF(%s, CURRENT_TIMESTAMP, consent_updated_at),
                    opt_out_reason = %s,
                    notes = %s
                WHERE id = %s AND hospital_id = %s AND deleted_at IS NULL
                """,
                (
                    patient_code,
                    full_name,
                    phone_number,
                    preferred_language,
                    department,
                    tags,
                    new_consent,
                    consent_changed,
                    opt_out_reason,
                    notes,
                    patient_id,
                    hospital_id,
                ),
            )
            if consent_changed:
                log_consent_change(
                    cur,
                    patient_id=patient_id,
                    previous_status=existing["consent_status"],
                    new_status=new_consent,
                    source="admin_ui",
                    reason=opt_out_reason,
                    changed_by=admin_id,
                    hospital_id=hospital_id,
                )
    except IntegrityError as exc:
        raise APIError("Another patient already uses this phone number or patient_code.", 409) from exc

    return get_patient_by_id(hospital_id, patient_id)


def update_patient_consent(hospital_id, patient_id, consent_status, reason, admin_id, source="admin_ui", actor_role="admin"):
    """Update only consent status and append to consent_audit_logs."""
    existing = get_patient_by_id(hospital_id, patient_id)
    new_consent = validate_consent_status(consent_status)
    if actor_role not in {"super_admin", "admin"} and new_consent == "opted_in" and existing["consent_status"] != "opted_in":
        raise APIError("Only Super Admin or Hospital Admin can set patient consent to opted_in.", 403)
    clean_reason = (reason or "").strip()[:255] or None

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE patients
            SET consent_status = %s,
                consent_updated_at = CURRENT_TIMESTAMP,
                opt_out_reason = %s
            WHERE id = %s AND hospital_id = %s AND deleted_at IS NULL
            """,
            (new_consent, clean_reason, patient_id, hospital_id),
        )
        log_consent_change(
            cur,
            patient_id=patient_id,
            previous_status=existing["consent_status"],
            new_status=new_consent,
            source=source,
            reason=clean_reason,
            changed_by=admin_id,
            hospital_id=hospital_id,
        )

    return get_patient_by_id(hospital_id, patient_id)


def delete_patient(hospital_id, patient_id, admin_id=None):
    """Soft-delete a patient contact while preserving consent_audit_logs and message history."""
    existing = get_patient_by_id(hospital_id, patient_id)
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE patients
            SET deleted_at = UTC_TIMESTAMP(),
                deleted_by = %s,
                consent_status = 'opted_out',
                consent_updated_at = CURRENT_TIMESTAMP,
                opt_out_reason = COALESCE(opt_out_reason, 'Contact deleted by admin')
            WHERE id = %s AND hospital_id = %s AND deleted_at IS NULL
            """,
            (admin_id, patient_id, hospital_id),
        )
        if existing["consent_status"] != "opted_out":
            log_consent_change(
                cur,
                patient_id=patient_id,
                previous_status=existing["consent_status"],
                new_status="opted_out",
                source="admin_ui",
                reason="Contact soft-deleted by admin",
                changed_by=admin_id,
                hospital_id=hospital_id,
            )


def restore_patient(hospital_id, patient_id, admin_id=None):
    """Restore a soft-deleted patient contact with safe 'pending' consent status."""
    existing = get_patient_by_id(hospital_id, patient_id, include_deleted=True)
    if existing["deleted_at"] is None:
        raise APIError("Patient contact is not deleted.", 400)

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE patients
            SET deleted_at = NULL,
                deleted_by = NULL,
                consent_status = 'pending',
                consent_updated_at = CURRENT_TIMESTAMP,
                opt_out_reason = NULL
            WHERE id = %s AND hospital_id = %s
            """,
            (patient_id, hospital_id),
        )
        log_consent_change(
            cur,
            patient_id=patient_id,
            previous_status=existing["consent_status"],
            new_status="pending",
            source="admin_ui",
            reason="Contact restored (requires fresh consent)",
            changed_by=admin_id,
            hospital_id=hospital_id,
        )
    return get_patient_by_id(hospital_id, patient_id)


def import_patients_from_csv(hospital_id, file_bytes, admin_id, duplicate_mode="skip", actor_role="admin"):
    """Validate and import patient contacts from a UTF-8 CSV upload (defaults consent to pending)."""
    if duplicate_mode not in {"skip", "update"}:
        raise APIError("duplicate_mode must be 'skip' or 'update'.", 400)

    try:
        text = file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise APIError("CSV file must be UTF-8 encoded.", 400) from exc

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise APIError("CSV file is empty or missing a header row.", 400)

    normalized_headers = {h.strip().lower(): h for h in reader.fieldnames if h}
    if "full_name" not in normalized_headers or "phone_number" not in normalized_headers:
        raise APIError(
            "CSV must include 'full_name' and 'phone_number' columns.",
            400,
        )

    inserted = 0
    updated = 0
    skipped = 0
    errors = []

    with db_cursor(commit=True) as cur:
        for row_num, raw_row in enumerate(reader, start=2):
            if row_num - 1 > MAX_CSV_ROWS:
                raise APIError(f"CSV exceeds maximum allowed {MAX_CSV_ROWS} rows per upload.", 400)

            row = {k.strip().lower(): (v.strip() if v is not None else "") for k, v in raw_row.items() if k}
            full_name = row.get("full_name", "")
            raw_phone = row.get("phone_number", "")

            if not full_name:
                errors.append({"row": row_num, "phone_number": raw_phone, "reason": "Missing full_name"})
                continue

            try:
                phone_number = normalize_phone_number(raw_phone)
                consent_status = validate_consent_status(
                    row.get("consent_status"), default=DEFAULT_CONSENT_STATUS
                )
            except APIError as exc:
                errors.append({"row": row_num, "phone_number": raw_phone, "reason": exc.message})
                continue

            if actor_role not in {"super_admin", "admin"} and consent_status == "opted_in":
                errors.append({
                    "row": row_num,
                    "phone_number": phone_number,
                    "reason": "Only Super Admin or Hospital Admin may import contacts as opted_in",
                })
                continue

            patient_code = row.get("patient_code") or None
            preferred_language = (row.get("preferred_language") or "en")[:20]
            department = (row.get("department") or "")[:100] or None
            tags = (row.get("tags") or "")[:255] or None
            notes = (row.get("notes") or "")[:500] or None

            cur.execute(
                "SELECT id, consent_status, deleted_at FROM patients WHERE hospital_id = %s AND phone_number = %s",
                (hospital_id, phone_number),
            )
            existing = cur.fetchone()

            if existing:
                if existing["deleted_at"] is not None:
                    errors.append({
                        "row": row_num,
                        "phone_number": phone_number,
                        "reason": "Contact is soft-deleted; restore manually before updating",
                    })
                    continue
                if duplicate_mode == "skip":
                    skipped += 1
                    continue

                cur.execute(
                    """
                    UPDATE patients
                    SET full_name = %s,
                        preferred_language = %s,
                        department = COALESCE(%s, department),
                        tags = COALESCE(%s, tags),
                        notes = COALESCE(%s, notes),
                        consent_status = %s,
                        consent_updated_at = IF(consent_status != %s, CURRENT_TIMESTAMP, consent_updated_at)
                    WHERE id = %s AND hospital_id = %s
                    """,
                    (
                        full_name,
                        preferred_language,
                        department,
                        tags,
                        notes,
                        consent_status,
                        consent_status,
                        existing["id"],
                        hospital_id,
                    ),
                )
                if existing["consent_status"] != consent_status:
                    log_consent_change(
                        cur,
                        patient_id=existing["id"],
                        previous_status=existing["consent_status"],
                        new_status=consent_status,
                        source="csv_import",
                        reason="Updated via CSV import",
                        changed_by=admin_id,
                        hospital_id=hospital_id,
                    )
                updated += 1
                continue

            if patient_code:
                cur.execute(
                    "SELECT id FROM patients WHERE hospital_id = %s AND patient_code = %s",
                    (hospital_id, patient_code),
                )
                if cur.fetchone():
                    errors.append({
                        "row": row_num,
                        "phone_number": phone_number,
                        "reason": f"Duplicate patient_code '{patient_code}'",
                    })
                    continue

            try:
                cur.execute(
                    """
                    INSERT INTO patients
                        (hospital_id, patient_code, full_name, phone_number, preferred_language,
                         department, tags, consent_status, notes, created_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        hospital_id,
                        patient_code,
                        full_name,
                        phone_number,
                        preferred_language,
                        department,
                        tags,
                        consent_status,
                        notes,
                        admin_id,
                    ),
                )
                patient_id = cur.lastrowid
                log_consent_change(
                    cur,
                    patient_id=patient_id,
                    previous_status=None,
                    new_status=consent_status,
                    source="csv_import",
                    reason="Initial CSV import",
                    changed_by=admin_id,
                    hospital_id=hospital_id,
                )
                inserted += 1
            except IntegrityError:
                errors.append({
                    "row": row_num,
                    "phone_number": phone_number,
                    "reason": "Duplicate phone number or patient_code conflict",
                })

    return {
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "failed_count": len(errors),
        "errors": errors[:50],
    }
