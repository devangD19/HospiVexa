import csv
from datetime import date
import io
import re
from mysql.connector import IntegrityError
from database.db import db_cursor
from services.errors import APIError
from services.validation import normalize_phone_number, sanitize_csv_cell, validate_email

ALLOWED_CONSENT_STATUSES = {"opted_in", "opted_out", "pending"}
DEFAULT_CONSENT_STATUS = "pending"
_SUBSCRIPTION_ALIASES = {
    "subscribed": "opted_in",
    "unsubscribed": "opted_out",
}
ALLOWED_GENDERS = {"female", "male", "other", "prefer_not_to_say"}
MAX_CSV_ROWS = 5000

_SORT_COLUMNS = {
    "id": "id",
    "full_name": "full_name",
    "created_at": "created_at",
    "department": "department",
    "consent_status": "consent_status",
    "age": "age",
}
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _attach_whatsapp_status(row):
    """Attach simple 2-state WhatsApp communication preference alongside DB consent_status."""
    if not isinstance(row, dict):
        return row
    subscribed = row.get("consent_status") == "opted_in"
    row["is_subscribed"] = subscribed
    row["whatsapp_status"] = "subscribed" if subscribed else "unsubscribed"
    return row


def validate_consent_status(status_value, default=DEFAULT_CONSENT_STATUS):
    """Validate WhatsApp subscription / consent status (accepts subscribed/unsubscribed aliases)."""
    raw = "" if status_value is None else str(status_value).strip().lower()
    raw = _SUBSCRIPTION_ALIASES.get(raw, raw)
    status = raw or default
    if status not in ALLOWED_CONSENT_STATUSES:
        raise APIError(
            "Invalid whatsapp_status/consent_status "
            f"'{status}'. Must be one of: subscribed, unsubscribed, opted_in, opted_out, pending.",
            400,
        )
    return status


def _parse_dob_and_age(dob_raw, age_raw):
    dob = None
    if dob_raw is not None and str(dob_raw).strip() != "":
        s = str(dob_raw).strip()
        if not _DATE_RE.match(s):
            raise APIError("date_of_birth must be in YYYY-MM-DD format.", 400)
        try:
            dob_date = date.fromisoformat(s)
        except ValueError as exc:
            raise APIError("date_of_birth is not a valid calendar date.", 400) from exc
        if dob_date > date.today():
            raise APIError("date_of_birth cannot be in the future.", 400)
        dob = s
        today = date.today()
        computed_age = today.year - dob_date.year - ((today.month, today.day) < (dob_date.month, dob_date.day))
        return dob, max(0, min(130, computed_age))

    age = None
    if age_raw is not None and str(age_raw).strip() != "":
        try:
            age = int(age_raw)
        except (TypeError, ValueError) as exc:
            raise APIError("age must be an integer between 0 and 130.", 400) from exc
        if age < 0 or age > 130:
            raise APIError("age must be between 0 and 130.", 400)
    return dob, age


def _clean_gender(gender_raw):
    if gender_raw is None or str(gender_raw).strip() == "":
        return None
    g = str(gender_raw).strip().lower().replace(" ", "_")
    if g not in ALLOWED_GENDERS:
        raise APIError(f"Invalid gender '{g}'. Allowed: {', '.join(sorted(ALLOWED_GENDERS))}.", 400)
    return g


def parse_tags_list(raw_tags):
    if raw_tags is None:
        return []
    if isinstance(raw_tags, list):
        tokens = raw_tags
    else:
        tokens = re.split(r"[;,]+", str(raw_tags))
    seen = []
    for t in tokens:
        clean = str(t).strip().lower()[:60]
        if clean and clean not in seen:
            seen.append(clean)
    return seen[:20]


def _sync_patient_tags(cur, hospital_id, patient_id, tags_list):
    cur.execute(
        "DELETE FROM patient_tags WHERE hospital_id = %s AND patient_id = %s",
        (hospital_id, patient_id),
    )
    for tag in tags_list:
        cur.execute(
            """
            INSERT INTO patient_tags (hospital_id, patient_id, tag)
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE id = id
            """,
            (hospital_id, patient_id, tag),
        )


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


def list_hospital_tags(hospital_id):
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT pt.tag, COUNT(*) AS patient_count
            FROM patient_tags pt
            JOIN patients p ON pt.patient_id = p.id
            WHERE pt.hospital_id = %s AND p.deleted_at IS NULL
            GROUP BY pt.tag
            ORDER BY pt.tag ASC
            """,
            (hospital_id,),
        )
        return cur.fetchall()


def list_patients(
    hospital_id,
    search=None,
    department=None,
    category=None,
    consent_status=None,
    tag=None,
    gender=None,
    min_age=None,
    max_age=None,
    sort_by="id",
    sort_dir="desc",
    page=1,
    limit=25,
    offset=0,
    include_deleted=False,
):
    """Query paginated patient contacts strictly scoped to hospital_id."""
    where_clauses = ["hospital_id = %s"]
    params = [hospital_id]

    if not include_deleted:
        where_clauses.append("deleted_at IS NULL")

    if search:
        like_term = f"%{search.strip()}%"
        where_clauses.append(
            "(full_name LIKE %s OR phone_number LIKE %s OR email LIKE %s OR patient_code LIKE %s OR tags LIKE %s)"
        )
        params.extend([like_term, like_term, like_term, like_term, like_term])

    if department:
        where_clauses.append("department = %s")
        params.append(department.strip())

    if category:
        where_clauses.append("category = %s")
        params.append(category.strip())

    if consent_status:
        raw_filter = str(consent_status).strip().lower()
        if raw_filter == "unsubscribed":
            where_clauses.append("consent_status IN ('pending', 'opted_out')")
        elif raw_filter == "subscribed":
            where_clauses.append("consent_status = 'opted_in'")
        else:
            status = validate_consent_status(consent_status)
            where_clauses.append("consent_status = %s")
            params.append(status)

    if gender:
        where_clauses.append("gender = %s")
        params.append(_clean_gender(gender))

    if min_age is not None and str(min_age).strip() != "":
        try:
            where_clauses.append("age >= %s")
            params.append(int(min_age))
        except ValueError as exc:
            raise APIError("min_age must be an integer.", 400) from exc

    if max_age is not None and str(max_age).strip() != "":
        try:
            where_clauses.append("age <= %s")
            params.append(int(max_age))
        except ValueError as exc:
            raise APIError("max_age must be an integer.", 400) from exc

    if tag:
        clean_tag = tag.strip().lower()
        where_clauses.append(
            "EXISTS (SELECT 1 FROM patient_tags pt WHERE pt.patient_id = patients.id AND pt.hospital_id = %s AND pt.tag = %s)"
        )
        params.extend([hospital_id, clean_tag])

    order_col = _SORT_COLUMNS.get((sort_by or "id").strip().lower(), "id")
    order_dir = "ASC" if (sort_dir or "desc").strip().lower() == "asc" else "DESC"
    where_sql = f"WHERE {' AND '.join(where_clauses)}"

    with db_cursor() as cur:
        cur.execute(f"SELECT COUNT(*) AS total FROM patients {where_sql}", tuple(params))
        total = cur.fetchone()["total"]

        cur.execute(
            f"""
            SELECT id, patient_code, full_name, phone_number, email, date_of_birth, age, gender,
                   preferred_language, department, category, tags, consent_status,
                   consent_updated_at, opt_out_reason, notes, deleted_at, created_at, updated_at
            FROM patients
            {where_sql}
            ORDER BY {order_col} {order_dir}
            LIMIT %s OFFSET %s
            """,
            tuple(params + [limit, offset]),
        )
        rows = [_attach_whatsapp_status(r) for r in cur.fetchall()]

        cur.execute(
            """
            SELECT DISTINCT department FROM patients
            WHERE hospital_id = %s AND deleted_at IS NULL AND department IS NOT NULL AND department != ''
            ORDER BY department ASC
            """,
            (hospital_id,),
        )
        departments = [r["department"] for r in cur.fetchall()]

        cur.execute(
            """
            SELECT DISTINCT category FROM patients
            WHERE hospital_id = %s AND deleted_at IS NULL AND category IS NOT NULL AND category != ''
            ORDER BY category ASC
            """,
            (hospital_id,),
        )
        categories = [r["category"] for r in cur.fetchall()]

    total_pages = max(1, (total + limit - 1) // limit)
    return {
        "patients": rows,
        "departments": departments,
        "categories": categories,
        "pagination": {
            "page": page,
            "limit": limit,
            "total": total,
            "total_pages": total_pages,
        },
    }


def create_patient(hospital_id, data, admin_id, actor_role="admin"):
    """Create a single patient contact with normalized phone number, tags, and consent log."""
    full_name = data["full_name"].strip()
    if not full_name:
        raise APIError("full_name cannot be empty.", 400)
    phone_number = normalize_phone_number(data["phone_number"])
    email = validate_email(data["email"]) if (data.get("email") or "").strip() else None
    dob, age = _parse_dob_and_age(data.get("date_of_birth"), data.get("age"))
    gender = _clean_gender(data.get("gender"))
    patient_code = (data.get("patient_code") or "").strip() or None
    preferred_language = (data.get("preferred_language") or "en").strip()[:20]
    department = (data.get("department") or "").strip()[:100] or None
    category = (data.get("category") or "").strip()[:80] or None
    tag_list = parse_tags_list(data.get("tags"))
    tags_str = ";".join(tag_list)[:255] or None
    raw_pref = data.get("whatsapp_status") if data.get("whatsapp_status") is not None else data.get("consent_status")
    consent_status = validate_consent_status(raw_pref, default=DEFAULT_CONSENT_STATUS)
    if actor_role not in {"super_admin", "admin", "staff"} and consent_status == "opted_in":
        raise APIError("Only Hospital Admin or Hospital Staff can record patient opt-in consent.", 403)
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
            raise APIError("A patient contact with this phone number already exists in your hospital.", 409)
        if patient_code:
            cur.execute(
                "SELECT id FROM patients WHERE hospital_id = %s AND patient_code = %s",
                (hospital_id, patient_code),
            )
            if cur.fetchone():
                raise APIError("A patient contact with this patient_code already exists in your hospital.", 409)

    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                INSERT INTO patients
                    (hospital_id, patient_code, full_name, phone_number, email, date_of_birth, age, gender,
                     preferred_language, department, category, tags, consent_status, opt_out_reason, notes, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    hospital_id,
                    patient_code,
                    full_name,
                    phone_number,
                    email,
                    dob,
                    age,
                    gender,
                    preferred_language,
                    department,
                    category,
                    tags_str,
                    consent_status,
                    opt_out_reason,
                    notes,
                    admin_id,
                ),
            )
            patient_id = cur.lastrowid
            _sync_patient_tags(cur, hospital_id, patient_id, tag_list)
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
            "SELECT tag FROM patient_tags WHERE hospital_id = %s AND patient_id = %s ORDER BY tag ASC",
            (hospital_id, patient_id),
        )
        patient["tag_list"] = [r["tag"] for r in cur.fetchall()]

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
    return _attach_whatsapp_status(patient)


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
    email = (
        (validate_email(data["email"]) if (data.get("email") or "").strip() else None)
        if "email" in data
        else existing.get("email")
    )
    if "date_of_birth" in data or "age" in data:
        dob_in = data.get("date_of_birth") if "date_of_birth" in data else existing.get("date_of_birth")
        age_in = data.get("age") if "age" in data else existing.get("age")
        dob, age = _parse_dob_and_age(dob_in, age_in)
    else:
        dob, age = existing.get("date_of_birth"), existing.get("age")

    gender = _clean_gender(data["gender"]) if "gender" in data else existing.get("gender")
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
    category = (
        (data.get("category") or "").strip()[:80] or None
        if "category" in data
        else existing.get("category")
    )
    if "tags" in data:
        tag_list = parse_tags_list(data.get("tags"))
        tags_str = ";".join(tag_list)[:255] or None
    else:
        tag_list = existing.get("tag_list") or parse_tags_list(existing.get("tags"))
        tags_str = existing.get("tags")

    notes = (data.get("notes") or "").strip()[:500] or None if "notes" in data else existing["notes"]

    raw_new_pref = data.get("whatsapp_status") if data.get("whatsapp_status") is not None else data.get("consent_status")
    new_consent = (
        validate_consent_status(raw_new_pref)
        if raw_new_pref is not None
        else existing["consent_status"]
    )
    consent_changed = new_consent != existing["consent_status"]
    if consent_changed and actor_role not in {"super_admin", "admin", "staff"} and new_consent == "opted_in":
        raise APIError("Only Hospital Admin or Hospital Staff can record patient opt-in consent.", 403)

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
                    email = %s,
                    date_of_birth = %s,
                    age = %s,
                    gender = %s,
                    preferred_language = %s,
                    department = %s,
                    category = %s,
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
                    email,
                    dob,
                    age,
                    gender,
                    preferred_language,
                    department,
                    category,
                    tags_str,
                    new_consent,
                    consent_changed,
                    opt_out_reason,
                    notes,
                    patient_id,
                    hospital_id,
                ),
            )
            if "tags" in data:
                _sync_patient_tags(cur, hospital_id, patient_id, tag_list)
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
    if actor_role not in {"super_admin", "admin", "staff"} and new_consent == "opted_in" and existing["consent_status"] != "opted_in":
        raise APIError("Only Hospital Admin or Hospital Staff can record patient opt-in consent.", 403)
    allowed_ui_sources = {"admin_ui", "api", "csv_import"}
    clean_source = source if source in allowed_ui_sources else "admin_ui"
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
            source=clean_source,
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


def export_patients_csv(hospital_id, consent_status=None, department=None, tag=None):
    """Generate formula-safe CSV export of active patients strictly inside hospital_id."""
    result = list_patients(
        hospital_id=hospital_id,
        consent_status=consent_status,
        department=department,
        tag=tag,
        page=1,
        limit=5000,
        offset=0,
    )
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "patient_code",
        "full_name",
        "phone_number",
        "email",
        "date_of_birth",
        "age",
        "gender",
        "preferred_language",
        "department",
        "category",
        "tags",
        "consent_status",
        "notes",
        "created_at",
    ])
    for p in result["patients"]:
        writer.writerow([
            sanitize_csv_cell(p.get("patient_code") or ""),
            sanitize_csv_cell(p.get("full_name") or ""),
            sanitize_csv_cell(p.get("phone_number") or ""),
            sanitize_csv_cell(p.get("email") or ""),
            sanitize_csv_cell(p.get("date_of_birth") or ""),
            sanitize_csv_cell(p.get("age") if p.get("age") is not None else ""),
            sanitize_csv_cell(p.get("gender") or ""),
            sanitize_csv_cell(p.get("preferred_language") or "en"),
            sanitize_csv_cell(p.get("department") or ""),
            sanitize_csv_cell(p.get("category") or ""),
            sanitize_csv_cell(p.get("tags") or ""),
            sanitize_csv_cell(p.get("consent_status") or "pending"),
            sanitize_csv_cell(p.get("notes") or ""),
            sanitize_csv_cell(p.get("created_at") or ""),
        ])
    return output.getvalue()


def import_patients_from_csv(hospital_id, file_bytes, admin_id, duplicate_mode="skip", actor_role="admin", column_mapping=None):
    """Validate and import patient contacts with optional CSV column mapping (defaults consent to pending)."""
    if duplicate_mode not in {"skip", "update"}:
        raise APIError("duplicate_mode must be 'skip' or 'update'.", 400)

    try:
        text = file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise APIError("CSV file must be UTF-8 encoded.", 400) from exc

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise APIError("CSV file is empty or missing a header row.", 400)

    cmap = {}
    if isinstance(column_mapping, dict):
        cmap = {k.strip().lower(): str(v).strip() for k, v in column_mapping.items() if v}

    def _get(raw_row, target_field):
        mapped_header = cmap.get(target_field)
        if mapped_header and mapped_header in raw_row:
            return (raw_row.get(mapped_header) or "").strip()
        for k, v in raw_row.items():
            if k and k.strip().lower() == target_field:
                return (v or "").strip()
        return ""

    inserted = 0
    updated = 0
    skipped = 0
    errors = []

    with db_cursor(commit=True) as cur:
        for row_num, raw_row in enumerate(reader, start=2):
            if row_num - 1 > MAX_CSV_ROWS:
                raise APIError(f"CSV exceeds maximum allowed {MAX_CSV_ROWS} rows per upload.", 400)

            full_name = _get(raw_row, "full_name")
            raw_phone = _get(raw_row, "phone_number")
            if not full_name:
                errors.append({"row": row_num, "phone_number": raw_phone, "reason": "Missing full_name"})
                continue

            try:
                phone_number = normalize_phone_number(raw_phone)
                consent_status = validate_consent_status(
                    _get(raw_row, "consent_status"), default=DEFAULT_CONSENT_STATUS
                )
                raw_email = _get(raw_row, "email")
                email = validate_email(raw_email) if raw_email else None
                dob, age = _parse_dob_and_age(_get(raw_row, "date_of_birth"), _get(raw_row, "age"))
                gender = _clean_gender(_get(raw_row, "gender"))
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

            patient_code = _get(raw_row, "patient_code") or None
            preferred_language = (_get(raw_row, "preferred_language") or "en")[:20]
            department = _get(raw_row, "department")[:100] or None
            category = _get(raw_row, "category")[:80] or None
            tag_list = parse_tags_list(_get(raw_row, "tags"))
            tags_str = ";".join(tag_list)[:255] or None
            notes = _get(raw_row, "notes")[:500] or None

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
                        email = COALESCE(%s, email),
                        date_of_birth = COALESCE(%s, date_of_birth),
                        age = COALESCE(%s, age),
                        gender = COALESCE(%s, gender),
                        preferred_language = %s,
                        department = COALESCE(%s, department),
                        category = COALESCE(%s, category),
                        tags = COALESCE(%s, tags),
                        notes = COALESCE(%s, notes),
                        consent_status = %s,
                        consent_updated_at = IF(consent_status != %s, CURRENT_TIMESTAMP, consent_updated_at)
                    WHERE id = %s AND hospital_id = %s
                    """,
                    (
                        full_name,
                        email,
                        dob,
                        age,
                        gender,
                        preferred_language,
                        department,
                        category,
                        tags_str,
                        notes,
                        consent_status,
                        consent_status,
                        existing["id"],
                        hospital_id,
                    ),
                )
                if tag_list:
                    _sync_patient_tags(cur, hospital_id, existing["id"], tag_list)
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
                        (hospital_id, patient_code, full_name, phone_number, email, date_of_birth, age, gender,
                         preferred_language, department, category, tags, consent_status, notes, created_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        hospital_id,
                        patient_code,
                        full_name,
                        phone_number,
                        email,
                        dob,
                        age,
                        gender,
                        preferred_language,
                        department,
                        category,
                        tags_str,
                        consent_status,
                        notes,
                        admin_id,
                    ),
                )
                patient_id = cur.lastrowid
                _sync_patient_tags(cur, hospital_id, patient_id, tag_list)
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
