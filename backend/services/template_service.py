import re
from mysql.connector import IntegrityError
from database.db import db_cursor
from services.errors import APIError

TEMPLATE_NAME_REGEX = re.compile(r"^[a-z0-9_]{2,150}$")
PLACEHOLDER_REGEX = re.compile(r"\{\{(\d+)\}\}")
ALLOWED_CATEGORIES = {"UTILITY", "MARKETING", "AUTHENTICATION"}
ALLOWED_STATUSES = {"APPROVED", "PENDING", "REJECTED", "DRAFT"}


def validate_template_name(name):
    """Validate Meta-compatible template name (lowercase, digits, underscores)."""
    clean = (name or "").strip()
    if not TEMPLATE_NAME_REGEX.match(clean):
        raise APIError(
            "Template name must be 2-150 characters using only lowercase letters, numbers, and underscores (e.g., appointment_reminder).",
            400,
        )
    return clean


def extract_variable_count(body_text, header_text=None):
    """Validate {{1}}, {{2}}, ... placeholders and return highest variable index."""
    combined = f"{header_text or ''}\n{body_text or ''}"
    indices = sorted({int(match) for match in PLACEHOLDER_REGEX.findall(combined)})
    if not indices:
        return 0
    expected = list(range(1, max(indices) + 1))
    if indices != expected:
        raise APIError(
            f"Template placeholders must be sequential starting at {{{{1}}}} (found: {indices}).",
            400,
        )
    return max(indices)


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


def list_templates(search=None, category=None, approval_status=None):
    """Return WhatsApp templates filtered by optional search, category, and status."""
    where_clauses = []
    params = []

    if search:
        term = f"%{search.strip()}%"
        where_clauses.append("(name LIKE %s OR body_text LIKE %s)")
        params.extend([term, term])

    if category:
        cat = category.strip().upper()
        if cat not in ALLOWED_CATEGORIES:
            raise APIError(f"Invalid category '{cat}'.", 400)
        where_clauses.append("category = %s")
        params.append(cat)

    if approval_status:
        status = approval_status.strip().upper()
        if status not in ALLOWED_STATUSES:
            raise APIError(f"Invalid approval_status '{status}'.", 400)
        where_clauses.append("approval_status = %s")
        params.append(status)

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    with db_cursor() as cur:
        cur.execute(
            f"""
            SELECT id, name, category, language_code, header_text, body_text,
                   footer_text, variable_count, meta_template_id, approval_status,
                   created_by, created_at, updated_at
            FROM whatsapp_templates
            {where_sql}
            ORDER BY id DESC
            """,
            tuple(params),
        )
        return cur.fetchall()


def get_template_by_id(template_id):
    """Fetch a single template by ID."""
    with db_cursor() as cur:
        cur.execute("SELECT * FROM whatsapp_templates WHERE id = %s", (template_id,))
        tpl = cur.fetchone()
    if not tpl:
        raise APIError("WhatsApp template not found.", 404)
    return tpl


def create_template(data, admin_id):
    """Create a WhatsApp message template."""
    name = validate_template_name(data.get("name"))
    category = (data.get("category") or "UTILITY").strip().upper()
    if category not in ALLOWED_CATEGORIES:
        raise APIError(f"Invalid category. Allowed: {', '.join(sorted(ALLOWED_CATEGORIES))}.", 400)

    language_code = (data.get("language_code") or "en").strip()[:20]
    header_text = (data.get("header_text") or "").strip()[:255] or None
    body_text = (data.get("body_text") or "").strip()
    if not body_text:
        raise APIError("body_text is required.", 400)
    footer_text = (data.get("footer_text") or "").strip()[:120] or None
    meta_template_id = (data.get("meta_template_id") or "").strip()[:100] or None

    approval_status = (data.get("approval_status") or "DRAFT").strip().upper()
    if approval_status not in ALLOWED_STATUSES:
        raise APIError(f"Invalid approval_status. Allowed: {', '.join(sorted(ALLOWED_STATUSES))}.", 400)

    variable_count = extract_variable_count(body_text, header_text)

    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                INSERT INTO whatsapp_templates
                    (name, category, language_code, header_text, body_text, footer_text,
                     variable_count, meta_template_id, approval_status, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    name,
                    category,
                    language_code,
                    header_text,
                    body_text,
                    footer_text,
                    variable_count,
                    meta_template_id,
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

    return get_template_by_id(template_id)


def update_template(template_id, data):
    """Update an existing WhatsApp template."""
    existing = get_template_by_id(template_id)

    name = validate_template_name(data["name"]) if "name" in data else existing["name"]
    category = (data.get("category") or existing["category"]).strip().upper()
    if category not in ALLOWED_CATEGORIES:
        raise APIError("Invalid template category.", 400)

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
    meta_template_id = (
        (data.get("meta_template_id") or "").strip()[:100] or None
        if "meta_template_id" in data
        else existing["meta_template_id"]
    )
    approval_status = (data.get("approval_status") or existing["approval_status"]).strip().upper()
    if approval_status not in ALLOWED_STATUSES:
        raise APIError("Invalid approval_status.", 400)

    variable_count = extract_variable_count(body_text, header_text)

    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                UPDATE whatsapp_templates
                SET name = %s,
                    category = %s,
                    language_code = %s,
                    header_text = %s,
                    body_text = %s,
                    footer_text = %s,
                    variable_count = %s,
                    meta_template_id = %s,
                    approval_status = %s
                WHERE id = %s
                """,
                (
                    name,
                    category,
                    language_code,
                    header_text,
                    body_text,
                    footer_text,
                    variable_count,
                    meta_template_id,
                    approval_status,
                    template_id,
                ),
            )
    except IntegrityError as exc:
        raise APIError(
            f"A template named '{name}' with language '{language_code}' already exists.",
            409,
        ) from exc

    return get_template_by_id(template_id)


def delete_template(template_id):
    """Delete a template if not referenced by existing campaigns."""
    get_template_by_id(template_id)
    try:
        with db_cursor(commit=True) as cur:
            cur.execute("DELETE FROM whatsapp_templates WHERE id = %s", (template_id,))
    except IntegrityError as exc:
        raise APIError(
            "Cannot delete this template because it is already used by one or more campaigns.",
            409,
        ) from exc
