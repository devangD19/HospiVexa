"""Central Platform Template Library managed by Platform Admin; copied independently by hospitals."""

import json
import re
from mysql.connector import IntegrityError
from database.db import db_cursor
from services.errors import APIError
from services.template_service import (
    ALLOWED_CATEGORIES,
    create_template,
    extract_template_variable_counts,
    validate_buttons,
    validate_template_name,
    validate_use_case_category,
)


def _serialize_library_template(row):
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
    row["is_published"] = bool(row.get("is_published", False))
    row["is_archived"] = bool(row.get("is_archived", False))
    return row


def list_platform_templates(
    search=None,
    use_case_category=None,
    meta_category=None,
    published_only=False,
    include_archived=False,
):
    """List platform library templates (hospitals pass published_only=True, include_archived=False)."""
    where_clauses = []
    params = []

    if published_only:
        where_clauses.append("is_published = TRUE")
    if not include_archived:
        where_clauses.append("is_archived = FALSE")
    if search:
        term = f"%{search.strip()}%"
        where_clauses.append("(name LIKE %s OR body_text LIKE %s OR use_case_category LIKE %s)")
        params.extend([term, term, term])
    if use_case_category:
        uc = validate_use_case_category(use_case_category)
        where_clauses.append("use_case_category = %s")
        params.append(uc)
    if meta_category:
        mc = meta_category.strip().upper()
        if mc not in ALLOWED_CATEGORIES:
            raise APIError(f"Invalid meta_category '{mc}'.", 400)
        where_clauses.append("meta_category = %s")
        params.append(mc)

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    with db_cursor() as cur:
        cur.execute(
            f"""
            SELECT id, name, use_case_category, meta_category, language_code,
                   header_text, body_text, footer_text, buttons_json,
                   variable_count, header_variable_count, body_variable_count,
                   is_published, is_archived, created_by, created_at, updated_at
            FROM platform_template_library
            {where_sql}
            ORDER BY id DESC
            """,
            tuple(params),
        )
        return [_serialize_library_template(r) for r in cur.fetchall()]


def get_platform_template_by_id(template_id, published_only=False):
    sql = "SELECT * FROM platform_template_library WHERE id = %s"
    if published_only:
        sql += " AND is_published = TRUE AND is_archived = FALSE"
    with db_cursor() as cur:
        cur.execute(sql, (int(template_id),))
        row = cur.fetchone()
    if not row:
        raise APIError("Platform template not found.", 404)
    return _serialize_library_template(row)


def create_platform_template(data, admin_id):
    name = validate_template_name(data.get("name"))
    use_case_category = validate_use_case_category(data.get("use_case_category"))
    meta_category = (data.get("meta_category") or data.get("category") or "UTILITY").strip().upper()
    if meta_category not in ALLOWED_CATEGORIES:
        raise APIError(f"Invalid meta_category. Allowed: {', '.join(sorted(ALLOWED_CATEGORIES))}.", 400)
    language_code = (data.get("language_code") or "en").strip()[:20]
    header_text = (data.get("header_text") or "").strip()[:255] or None
    body_text = (data.get("body_text") or "").strip()
    if not body_text:
        raise APIError("body_text is required.", 400)
    footer_text = (data.get("footer_text") or "").strip()[:120] or None
    buttons = validate_buttons(data.get("buttons"))
    is_published = bool(data.get("is_published", False))

    header_var_count, body_var_count, variable_count = extract_template_variable_counts(
        body_text, header_text
    )
    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                INSERT INTO platform_template_library (
                    name, use_case_category, meta_category, language_code,
                    header_text, body_text, footer_text, buttons_json,
                    variable_count, header_variable_count, body_variable_count,
                    is_published, is_archived, created_by
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, FALSE, %s)
                """,
                (
                    name,
                    use_case_category,
                    meta_category,
                    language_code,
                    header_text,
                    body_text,
                    footer_text,
                    json.dumps(buttons) if buttons else None,
                    variable_count,
                    header_var_count,
                    body_var_count,
                    is_published,
                    admin_id,
                ),
            )
            new_id = cur.lastrowid
    except IntegrityError as exc:
        raise APIError(
            f"A platform template named '{name}' with language '{language_code}' already exists.",
            409,
        ) from exc

    return get_platform_template_by_id(new_id)


def update_platform_template(template_id, data):
    existing = get_platform_template_by_id(template_id)
    name = validate_template_name(data["name"]) if "name" in data else existing["name"]
    use_case_category = (
        validate_use_case_category(data.get("use_case_category"))
        if "use_case_category" in data
        else existing["use_case_category"]
    )
    meta_category = (
        data.get("meta_category") or data.get("category") or existing["meta_category"]
    ).strip().upper()
    if meta_category not in ALLOWED_CATEGORIES:
        raise APIError("Invalid meta_category.", 400)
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
    is_published = bool(data["is_published"]) if "is_published" in data else existing["is_published"]

    header_var_count, body_var_count, variable_count = extract_template_variable_counts(
        body_text, header_text
    )
    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                UPDATE platform_template_library
                SET name = %s,
                    use_case_category = %s,
                    meta_category = %s,
                    language_code = %s,
                    header_text = %s,
                    body_text = %s,
                    footer_text = %s,
                    buttons_json = %s,
                    variable_count = %s,
                    header_variable_count = %s,
                    body_variable_count = %s,
                    is_published = %s
                WHERE id = %s
                """,
                (
                    name,
                    use_case_category,
                    meta_category,
                    language_code,
                    header_text,
                    body_text,
                    footer_text,
                    json.dumps(buttons) if buttons else None,
                    variable_count,
                    header_var_count,
                    body_var_count,
                    is_published,
                    int(template_id),
                ),
            )
    except IntegrityError as exc:
        raise APIError(
            f"A platform template named '{name}' with language '{language_code}' already exists.",
            409,
        ) from exc

    return get_platform_template_by_id(template_id)


def set_platform_template_published(template_id, published):
    get_platform_template_by_id(template_id)
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE platform_template_library SET is_published = %s WHERE id = %s",
            (bool(published), int(template_id)),
        )
    return get_platform_template_by_id(template_id)


def set_platform_template_archived(template_id, archived):
    get_platform_template_by_id(template_id)
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE platform_template_library
            SET is_archived = %s,
                is_published = IF(%s, FALSE, is_published)
            WHERE id = %s
            """,
            (bool(archived), bool(archived), int(template_id)),
        )
    return get_platform_template_by_id(template_id)


def copy_platform_template_to_hospital(hospital_id, platform_template_id, admin_id, custom_name=None):
    """Create an independent hospital-owned DRAFT copy from a published platform template."""
    src = get_platform_template_by_id(platform_template_id, published_only=True)
    if custom_name:
        target_name = validate_template_name(custom_name)
    else:
        base = re.sub(r"[^a-z0-9_]", "_", src["name"].lower())[:135]
        target_name = base
        suffix = 2
        with db_cursor() as cur:
            while True:
                cur.execute(
                    "SELECT 1 FROM whatsapp_templates WHERE hospital_id = %s AND name = %s AND language_code = %s LIMIT 1",
                    (hospital_id, target_name, src["language_code"]),
                )
                if not cur.fetchone():
                    break
                target_name = f"{base}_{suffix}"[:150]
                suffix += 1

    return create_template(
        hospital_id=hospital_id,
        data={
            "name": target_name,
            "category": src["meta_category"],
            "use_case_category": src["use_case_category"],
            "language_code": src["language_code"],
            "header_text": src["header_text"],
            "body_text": src["body_text"],
            "footer_text": src["footer_text"],
            "buttons": src["buttons"],
            "approval_status": "DRAFT",
        },
        admin_id=admin_id,
        actor_role="admin",
        template_origin="platform_copy",
        source_platform_template_id=src["id"],
    )
