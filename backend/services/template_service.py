import json
import re
from mysql.connector import IntegrityError
from database.db import db_cursor
from services.errors import APIError

TEMPLATE_NAME_REGEX = re.compile(r"^[a-z0-9_]{2,150}$")
PLACEHOLDER_REGEX = re.compile(r"\{\{(\d+)\}\}")
ALLOWED_CATEGORIES = {"UTILITY", "MARKETING", "AUTHENTICATION"}
ALLOWED_STATUSES = {"DRAFT", "PENDING", "SUBMITTED", "APPROVED", "REJECTED", "PAUSED", "DISABLED"}
ALLOWED_BUTTON_TYPES = {"QUICK_REPLY", "URL", "PHONE_NUMBER"}
USE_CASE_CATEGORIES = [
    "General Hospital Updates",
    "Appointment Reminders",
    "Health Awareness",
    "Follow-up Messages",
    "Preventive Healthcare",
    "Seasonal Campaigns",
    "Hospital Announcements",
    "Offers and Events",
]


def validate_template_name(name):
    """Validate Meta-compatible template name (lowercase, digits, underscores)."""
    clean = (name or "").strip()
    if not TEMPLATE_NAME_REGEX.match(clean):
        raise APIError(
            "Template name must be 2-150 characters using only lowercase letters, numbers, and underscores (e.g., appointment_reminder).",
            400,
        )
    return clean


def validate_use_case_category(value, default="General Hospital Updates"):
    clean = str(value or "").strip()
    if not clean:
        return default
    if clean not in USE_CASE_CATEGORIES:
        raise APIError(
            f"Invalid use_case_category '{clean}'. Allowed: {', '.join(USE_CASE_CATEGORIES)}.",
            400,
        )
    return clean


def validate_buttons(raw_buttons):
    """Validate optional Meta-compatible template buttons (up to 3)."""
    if raw_buttons is None or raw_buttons == "" or raw_buttons == []:
        return []
    if isinstance(raw_buttons, str):
        try:
            raw_buttons = json.loads(raw_buttons)
        except json.JSONDecodeError as exc:
            raise APIError("buttons must be a valid JSON list.", 400) from exc
    if not isinstance(raw_buttons, list):
        raise APIError("buttons must be a list.", 400)
    if len(raw_buttons) > 3:
        raise APIError("At most 3 buttons are supported per WhatsApp template.", 400)

    cleaned = []
    for idx, item in enumerate(raw_buttons):
        if not isinstance(item, dict):
            raise APIError(f"Button #{idx + 1} must be an object.", 400)
        b_type = str(item.get("type") or "QUICK_REPLY").strip().upper()
        if b_type not in ALLOWED_BUTTON_TYPES:
            raise APIError(f"Invalid button type '{b_type}'. Allowed: QUICK_REPLY, URL, PHONE_NUMBER.", 400)
        text = str(item.get("text") or "").strip()
        if not text or len(text) > 25:
            raise APIError(f"Button #{idx + 1} text is required (max 25 characters).", 400)
        entry = {"type": b_type, "text": text}
        if b_type == "URL":
            url = str(item.get("url") or "").strip()
            if not (url.startswith("https://") or url.startswith("http://")):
                raise APIError(f"Button #{idx + 1} URL must start with http:// or https://.", 400)
            entry["url"] = url[:300]
        elif b_type == "PHONE_NUMBER":
            phone = str(item.get("phone_number") or "").strip()
            if not phone or len(phone) > 25:
                raise APIError(f"Button #{idx + 1} requires a valid phone_number.", 400)
            entry["phone_number"] = phone
        cleaned.append(entry)
    return cleaned


def _serialize_template(row):
    if not isinstance(row, dict):
        return row
    raw_btns = row.get("buttons_json")
    if isinstance(raw_btns, str):
        try:
            btns = json.loads(raw_btns)
        except json.JSONDecodeError:
            btns = []
    elif isinstance(raw_btns, list):
        btns = raw_btns
    else:
        btns = []
    row["buttons"] = btns
    row["is_archived"] = bool(row.get("is_archived", False))
    row["use_case_category"] = row.get("use_case_category") or "General Hospital Updates"
    row["template_origin"] = row.get("template_origin") or "local"
    return row


def _validate_sequential(indices, label):
    if not indices:
        return 0
    expected = list(range(1, max(indices) + 1))
    if indices != expected:
        raise APIError(
            f"Template {label} placeholders must be sequential starting at {{{{1}}}} (found: {indices}).",
            400,
        )
    return max(indices)


def extract_template_variable_counts(body_text, header_text=None):
    """Validate header and body {{1}}, {{2}}, ... placeholders separately per Meta rules."""
    header_indices = sorted({int(m) for m in PLACEHOLDER_REGEX.findall(header_text or "")})
    body_indices = sorted({int(m) for m in PLACEHOLDER_REGEX.findall(body_text or "")})

    header_count = _validate_sequential(header_indices, "header")
    body_count = _validate_sequential(body_indices, "body")
    return header_count, body_count, header_count + body_count


def extract_variable_count(body_text, header_text=None):
    """Backward-compatible helper returning total template placeholder count."""
    _, _, total = extract_template_variable_counts(body_text, header_text)
    return total


def render_template_text(text, variables):
    """Substitute {{1}}, {{2}} placeholders using a dict or list of values."""
    if not text:
        return ""
    var_map = {}
    if isinstance(variables, list):
        var_map = {str(idx + 1): str(val) for idx, val in enumerate(variables)}
    elif isinstance(variables, dict):
        var_map = {str(k): str(v) for k, v in variables.items()}

    def _replace(match):
        key = match.group(1)
        return var_map.get(key, match.group(0))

    return PLACEHOLDER_REGEX.sub(_replace, text)


def list_templates(
    hospital_id,
    search=None,
    category=None,
    use_case_category=None,
    approval_status=None,
    include_archived=False,
):
    """Return WhatsApp templates strictly scoped to hospital_id."""
    where_clauses = ["hospital_id = %s"]
    params = [hospital_id]

    if not include_archived:
        where_clauses.append("is_archived = FALSE")

    if search:
        term = f"%{search.strip()}%"
        where_clauses.append("(name LIKE %s OR body_text LIKE %s OR use_case_category LIKE %s)")
        params.extend([term, term, term])

    if category:
        cat = category.strip().upper()
        if cat not in ALLOWED_CATEGORIES:
            raise APIError(f"Invalid category '{cat}'.", 400)
        where_clauses.append("category = %s")
        params.append(cat)

    if use_case_category:
        uc = validate_use_case_category(use_case_category)
        where_clauses.append("use_case_category = %s")
        params.append(uc)

    if approval_status:
        status = approval_status.strip().upper()
        if status not in ALLOWED_STATUSES:
            raise APIError(f"Invalid approval_status '{status}'.", 400)
        where_clauses.append("approval_status = %s")
        params.append(status)

    where_sql = f"WHERE {' AND '.join(where_clauses)}"

    with db_cursor() as cur:
        cur.execute(
            f"""
            SELECT id, name, category, use_case_category, language_code, header_text, body_text,
                   footer_text, buttons_json, variable_count, header_variable_count, body_variable_count,
                   meta_template_id, source_platform_template_id, template_origin,
                   approval_status, is_archived, created_by, created_at, updated_at
            FROM whatsapp_templates
            {where_sql}
            ORDER BY id DESC
            """,
            tuple(params),
        )
        return [_serialize_template(r) for r in cur.fetchall()]


def get_template_by_id(hospital_id, template_id):
    """Fetch a single template by ID strictly within hospital_id."""
    with db_cursor() as cur:
        cur.execute(
            "SELECT * FROM whatsapp_templates WHERE id = %s AND hospital_id = %s",
            (template_id, hospital_id),
        )
        tpl = cur.fetchone()
    if not tpl:
        raise APIError("WhatsApp template not found.", 404)
    return _serialize_template(tpl)


def create_template(hospital_id, data, admin_id, actor_role="admin", template_origin="local", source_platform_template_id=None):
    """Create a WhatsApp message template (defaults honestly to DRAFT)."""
    name = validate_template_name(data.get("name"))
    category = (data.get("category") or "UTILITY").strip().upper()
    if category not in ALLOWED_CATEGORIES:
        raise APIError(f"Invalid category. Allowed: {', '.join(sorted(ALLOWED_CATEGORIES))}.", 400)
    use_case_category = validate_use_case_category(data.get("use_case_category"))

    language_code = (data.get("language_code") or "en").strip()[:20]
    header_text = (data.get("header_text") or "").strip()[:255] or None
    body_text = (data.get("body_text") or "").strip()
    if not body_text:
        raise APIError("body_text is required.", 400)
    footer_text = (data.get("footer_text") or "").strip()[:120] or None
    buttons = validate_buttons(data.get("buttons"))
    meta_template_id = (data.get("meta_template_id") or "").strip()[:100] or None

    approval_status = (data.get("approval_status") or "DRAFT").strip().upper()
    if approval_status not in ALLOWED_STATUSES:
        raise APIError(f"Invalid approval_status. Allowed: {', '.join(sorted(ALLOWED_STATUSES))}.", 400)
    if actor_role not in {"super_admin", "admin"} and approval_status in {"APPROVED", "REJECTED", "PAUSED", "DISABLED"}:
        raise APIError("Only Hospital Admin can set template Meta approval status.", 403)

    header_var_count, body_var_count, variable_count = extract_template_variable_counts(
        body_text, header_text
    )

    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                INSERT INTO whatsapp_templates
                    (hospital_id, name, category, use_case_category, language_code,
                     header_text, body_text, footer_text, buttons_json,
                     variable_count, header_variable_count, body_variable_count,
                     meta_template_id, source_platform_template_id, template_origin,
                     approval_status, is_archived, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, FALSE, %s)
                """,
                (
                    hospital_id,
                    name,
                    category,
                    use_case_category,
                    language_code,
                    header_text,
                    body_text,
                    footer_text,
                    json.dumps(buttons) if buttons else None,
                    variable_count,
                    header_var_count,
                    body_var_count,
                    meta_template_id,
                    source_platform_template_id,
                    template_origin,
                    approval_status,
                    admin_id,
                ),
            )
            template_id = cur.lastrowid
    except IntegrityError as exc:
        raise APIError(
            f"A template named '{name}' with language '{language_code}' already exists.",
            409,
        ) from exc

    return get_template_by_id(hospital_id, template_id)


def update_template(hospital_id, template_id, data, actor_role="admin"):
    """Update an existing WhatsApp template strictly within hospital_id."""
    existing = get_template_by_id(hospital_id, template_id)

    name = validate_template_name(data["name"]) if "name" in data else existing["name"]
    category = (data.get("category") or existing["category"]).strip().upper()
    if category not in ALLOWED_CATEGORIES:
        raise APIError("Invalid template category.", 400)
    use_case_category = (
        validate_use_case_category(data.get("use_case_category"))
        if "use_case_category" in data
        else existing["use_case_category"]
    )

    language_code = (data.get("language_code") or existing["language_code"]).strip()[:20]
    header_text = (
        (data.get("header_text") or "").strip()[:255] or None
        if "header_text" in data
        else existing["header_text"]
    )
    body_text = (data.get("body_text") if "body_text" in data else existing["body_text"] or "").strip()
    if not body_text:
        raise APIError("body_text cannot be empty.", 400)
    footer_text = (
        (data.get("footer_text") or "").strip()[:120] or None
        if "footer_text" in data
        else existing["footer_text"]
    )
    buttons = validate_buttons(data["buttons"]) if "buttons" in data else existing["buttons"]
    meta_template_id = (
        (data.get("meta_template_id") or "").strip()[:100] or None
        if "meta_template_id" in data
        else existing["meta_template_id"]
    )
    approval_status = (data.get("approval_status") or existing["approval_status"]).strip().upper()
    if approval_status not in ALLOWED_STATUSES:
        raise APIError("Invalid approval_status.", 400)
    if (
        actor_role not in {"super_admin", "admin"}
        and approval_status != existing["approval_status"]
        and approval_status in {"APPROVED", "REJECTED", "PAUSED", "DISABLED"}
    ):
        raise APIError("Only Hospital Admin can set template Meta approval status.", 403)

    header_var_count, body_var_count, variable_count = extract_template_variable_counts(
        body_text, header_text
    )

    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                UPDATE whatsapp_templates
                SET name = %s,
                    category = %s,
                    use_case_category = %s,
                    language_code = %s,
                    header_text = %s,
                    body_text = %s,
                    footer_text = %s,
                    buttons_json = %s,
                    variable_count = %s,
                    header_variable_count = %s,
                    body_variable_count = %s,
                    meta_template_id = %s,
                    approval_status = %s
                WHERE id = %s AND hospital_id = %s
                """,
                (
                    name,
                    category,
                    use_case_category,
                    language_code,
                    header_text,
                    body_text,
                    footer_text,
                    json.dumps(buttons) if buttons else None,
                    variable_count,
                    header_var_count,
                    body_var_count,
                    meta_template_id,
                    approval_status,
                    template_id,
                    hospital_id,
                ),
            )
    except IntegrityError as exc:
        raise APIError(
            f"A template named '{name}' with language '{language_code}' already exists.",
            409,
        ) from exc

    return get_template_by_id(hospital_id, template_id)


def duplicate_template(hospital_id, template_id, admin_id):
    """Duplicate a hospital template as an independent local DRAFT copy."""
    orig = get_template_by_id(hospital_id, template_id)
    base_name = re.sub(r"[^a-z0-9_]", "_", orig["name"].lower())[:130]
    candidate = f"{base_name}_copy"
    suffix = 2
    with db_cursor() as cur:
        while True:
            cur.execute(
                "SELECT 1 FROM whatsapp_templates WHERE hospital_id = %s AND name = %s AND language_code = %s LIMIT 1",
                (hospital_id, candidate, orig["language_code"]),
            )
            if not cur.fetchone():
                break
            candidate = f"{base_name}_copy_{suffix}"[:150]
            suffix += 1

    return create_template(
        hospital_id=hospital_id,
        data={
            "name": candidate,
            "category": orig["category"],
            "use_case_category": orig["use_case_category"],
            "language_code": orig["language_code"],
            "header_text": orig["header_text"],
            "body_text": orig["body_text"],
            "footer_text": orig["footer_text"],
            "buttons": orig["buttons"],
            "approval_status": "DRAFT",
        },
        admin_id=admin_id,
        actor_role="admin",
        template_origin="local",
        source_platform_template_id=orig.get("source_platform_template_id"),
    )


def set_template_archived(hospital_id, template_id, archived=True):
    """Soft-archive or restore a hospital template without breaking campaign references."""
    get_template_by_id(hospital_id, template_id)
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE whatsapp_templates SET is_archived = %s WHERE id = %s AND hospital_id = %s",
            (bool(archived), template_id, hospital_id),
        )
    return get_template_by_id(hospital_id, template_id)


def delete_template(hospital_id, template_id):
    """Delete a template if not referenced by existing campaigns."""
    get_template_by_id(hospital_id, template_id)
    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                "DELETE FROM whatsapp_templates WHERE id = %s AND hospital_id = %s",
                (template_id, hospital_id),
            )
    except IntegrityError as exc:
        raise APIError(
            "Cannot delete this template because it is already used by one or more campaigns. Archive it instead.",
            409,
        ) from exc
