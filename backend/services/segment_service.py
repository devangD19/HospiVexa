"""Reusable hospital-scoped patient segmentation engine."""

import json
import re
from mysql.connector import IntegrityError
from database.db import db_cursor
from services.errors import APIError
from services.patient_service import ALLOWED_CONSENT_STATUSES, ALLOWED_GENDERS, parse_tags_list

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def sanitize_segment_rules(raw_rules):
    """Validate and normalize structured JSON audience rules."""
    if not isinstance(raw_rules, dict):
        raise APIError("filter_rules must be a JSON object.", 400)

    rules = {}
    tags = parse_tags_list(raw_rules.get("tags"))
    if tags:
        rules["tags"] = tags

    if raw_rules.get("department"):
        rules["department"] = str(raw_rules["department"]).strip()[:100]
    if raw_rules.get("category"):
        rules["category"] = str(raw_rules["category"]).strip()[:80]
    if raw_rules.get("gender"):
        g = str(raw_rules["gender"]).strip().lower().replace(" ", "_")
        if g not in ALLOWED_GENDERS:
            raise APIError(f"Invalid gender '{g}'.", 400)
        rules["gender"] = g
    if raw_rules.get("consent_status"):
        c = str(raw_rules["consent_status"]).strip().lower()
        if c not in ALLOWED_CONSENT_STATUSES:
            raise APIError(f"Invalid consent_status '{c}'.", 400)
        rules["consent_status"] = c

    for key in ("min_age", "max_age"):
        val = raw_rules.get(key)
        if val is not None and str(val).strip() != "":
            try:
                num = int(val)
            except (TypeError, ValueError) as exc:
                raise APIError(f"{key} must be an integer.", 400) from exc
            if num < 0 or num > 130:
                raise APIError(f"{key} must be between 0 and 130.", 400)
            rules[key] = num

    if "min_age" in rules and "max_age" in rules and rules["min_age"] > rules["max_age"]:
        raise APIError("min_age cannot exceed max_age.", 400)

    for key in ("created_after", "created_before"):
        val = raw_rules.get(key)
        if val is not None and str(val).strip() != "":
            s = str(val).strip()
            if not _DATE_RE.match(s):
                raise APIError(f"{key} must use YYYY-MM-DD format.", 400)
            rules[key] = s

    return rules


def _build_segment_where(hospital_id, rules, force_opted_in=False):
    clauses = ["p.hospital_id = %s", "p.deleted_at IS NULL"]
    params = [hospital_id]

    if force_opted_in:
        clauses.append("p.consent_status = 'opted_in'")
    elif rules.get("consent_status"):
        clauses.append("p.consent_status = %s")
        params.append(rules["consent_status"])

    if rules.get("department"):
        clauses.append("p.department = %s")
        params.append(rules["department"])
    if rules.get("category"):
        clauses.append("p.category = %s")
        params.append(rules["category"])
    if rules.get("gender"):
        clauses.append("p.gender = %s")
        params.append(rules["gender"])
    if "min_age" in rules:
        clauses.append("p.age >= %s")
        params.append(rules["min_age"])
    if "max_age" in rules:
        clauses.append("p.age <= %s")
        params.append(rules["max_age"])
    if rules.get("created_after"):
        clauses.append("DATE(p.created_at) >= %s")
        params.append(rules["created_after"])
    if rules.get("created_before"):
        clauses.append("DATE(p.created_at) <= %s")
        params.append(rules["created_before"])
    if rules.get("tags"):
        placeholders = ", ".join(["%s"] * len(rules["tags"]))
        clauses.append(
            f"EXISTS (SELECT 1 FROM patient_tags pt WHERE pt.patient_id = p.id AND pt.hospital_id = %s AND pt.tag IN ({placeholders}))"
        )
        params.extend([hospital_id] + rules["tags"])

    return " AND ".join(clauses), tuple(params)


def preview_segment_audience(hospital_id, raw_rules):
    rules = sanitize_segment_rules(raw_rules)
    where_all, params_all = _build_segment_where(hospital_id, rules, force_opted_in=False)
    where_elig, params_elig = _build_segment_where(hospital_id, rules, force_opted_in=True)

    with db_cursor() as cur:
        cur.execute(f"SELECT COUNT(*) AS cnt FROM patients p WHERE {where_all}", params_all)
        total = int(cur.fetchone()["cnt"])
        cur.execute(f"SELECT COUNT(*) AS cnt FROM patients p WHERE {where_elig}", params_elig)
        eligible = int(cur.fetchone()["cnt"])
        cur.execute(
            f"""
            SELECT p.id, p.full_name, p.phone_number, p.age, p.gender, p.department, p.tags, p.consent_status
            FROM patients p
            WHERE {where_all}
            ORDER BY p.id DESC
            LIMIT 10
            """,
            params_all,
        )
        sample = cur.fetchall()

    return {
        "total_matched": total,
        "eligible_opted_in": eligible,
        "excluded_consent": max(0, total - eligible),
        "sample_patients": sample,
        "rules": rules,
    }


def fetch_segment_patients(hospital_id, segment_id, opted_in_only=True):
    seg = get_segment_by_id(hospital_id, segment_id)
    rules = seg["filter_rules"]
    where_sql, params = _build_segment_where(hospital_id, rules, force_opted_in=opted_in_only)
    with db_cursor() as cur:
        cur.execute(
            f"""
            SELECT p.id, p.patient_code, p.full_name, p.phone_number, p.department, p.consent_status
            FROM patients p
            WHERE {where_sql}
            ORDER BY p.id ASC
            """,
            params,
        )
        return cur.fetchall()


def _parse_seg_row(row):
    raw = row.get("filter_rules_json")
    if isinstance(raw, str):
        try:
            row["filter_rules"] = json.loads(raw)
        except json.JSONDecodeError:
            row["filter_rules"] = {}
    elif isinstance(raw, dict):
        row["filter_rules"] = raw
    else:
        row["filter_rules"] = {}
    return row


def list_segments(hospital_id):
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, hospital_id, name, description, filter_rules_json, cached_count, created_by, created_at, updated_at
            FROM patient_segments
            WHERE hospital_id = %s
            ORDER BY id DESC
            """,
            (hospital_id,),
        )
        return [_parse_seg_row(r) for r in cur.fetchall()]


def get_segment_by_id(hospital_id, segment_id):
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT id, hospital_id, name, description, filter_rules_json, cached_count, created_by, created_at, updated_at
            FROM patient_segments
            WHERE id = %s AND hospital_id = %s
            """,
            (segment_id, hospital_id),
        )
        row = cur.fetchone()
    if not row:
        raise APIError("Patient segment not found.", 404)
    return _parse_seg_row(row)


def create_segment(hospital_id, data, admin_id):
    name = (data.get("name") or "").strip()[:120]
    if not name:
        raise APIError("Segment name is required.", 400)
    description = (data.get("description") or "").strip()[:400] or None
    rules = sanitize_segment_rules(data.get("filter_rules") or {})
    preview = preview_segment_audience(hospital_id, rules)

    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                INSERT INTO patient_segments (hospital_id, name, description, filter_rules_json, cached_count, created_by)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (hospital_id, name, description, json.dumps(rules), preview["eligible_opted_in"], admin_id),
            )
            seg_id = cur.lastrowid
    except IntegrityError as exc:
        raise APIError(f"A segment named '{name}' already exists in your hospital.", 409) from exc

    return get_segment_by_id(hospital_id, seg_id)


def update_segment(hospital_id, segment_id, data):
    existing = get_segment_by_id(hospital_id, segment_id)
    name = (data.get("name") if "name" in data else existing["name"]).strip()[:120]
    if not name:
        raise APIError("Segment name cannot be empty.", 400)
    description = (
        (data.get("description") or "").strip()[:400] or None
        if "description" in data
        else existing["description"]
    )
    rules = sanitize_segment_rules(data["filter_rules"]) if "filter_rules" in data else existing["filter_rules"]
    preview = preview_segment_audience(hospital_id, rules)

    try:
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                UPDATE patient_segments
                SET name = %s,
                    description = %s,
                    filter_rules_json = %s,
                    cached_count = %s
                WHERE id = %s AND hospital_id = %s
                """,
                (name, description, json.dumps(rules), preview["eligible_opted_in"], segment_id, hospital_id),
            )
    except IntegrityError as exc:
        raise APIError(f"A segment named '{name}' already exists in your hospital.", 409) from exc

    return get_segment_by_id(hospital_id, segment_id)


def delete_segment(hospital_id, segment_id):
    get_segment_by_id(hospital_id, segment_id)
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM patient_segments WHERE id = %s AND hospital_id = %s", (segment_id, hospital_id))
