from datetime import datetime, timedelta, timezone
import json
import logging
import threading
import uuid

from flask import current_app, has_app_context
from config.settings import Config
from database.db import db_cursor
from services.dispatch_queue_service import (
    cancel_pending_jobs,
    enqueue_campaign_jobs,
    process_dispatch_queue,
    refresh_campaign_queue_counters,
    retry_failed_jobs,
)
from services.errors import APIError
from services.segment_service import fetch_segment_patients
from services.template_service import get_template_by_id, render_template_text
from services.validation import normalize_phone_number
from services.whatsapp_service import get_hospital_whatsapp_status

logger = logging.getLogger(__name__)


def _is_simulated_mode():
    app_cfg = current_app.config if has_app_context() else {}
    return Config.is_simulated_whatsapp(app_cfg)


def record_campaign_event(cur, hospital_id, campaign_id, actor_id, event_type, message, metadata=None):
    """Append an immutable entry to campaign_events timeline."""
    cur.execute(
        """
        INSERT INTO campaign_events (hospital_id, campaign_id, actor_id, event_type, message, metadata_json)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (
            hospital_id,
            campaign_id,
            actor_id,
            str(event_type)[:50],
            str(message)[:255],
            json.dumps(metadata, default=str) if metadata is not None else None,
        ),
    )


def parse_scheduled_datetime(value, require_future=False):
    """Parse an ISO-8601 datetime string into naive UTC MySQL DATETIME."""
    if not value:
        return None
    clean = str(value).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc)
        else:
            dt = dt.replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise APIError(
            "Invalid scheduled_at datetime format. Use ISO format such as 2026-12-25T10:30:00Z.",
            400,
        ) from exc

    if require_future and dt < datetime.now(timezone.utc) - timedelta(seconds=30):
        raise APIError("Scheduled date and time must be in the future.", 400)

    return dt.replace(tzinfo=None)


def _resolve_var_list(patient, mapping, count):
    if count <= 0:
        return []
    var_map = mapping if isinstance(mapping, dict) else {}
    field_lookup = {
        "{{patient.full_name}}": patient.get("full_name") or "",
        "{{patient.department}}": patient.get("department") or "General",
        "{{patient.patient_code}}": patient.get("patient_code") or "",
        "{{patient.phone_number}}": patient.get("phone_number") or "",
    }
    resolved = []
    for idx in range(1, count + 1):
        raw_val = str(var_map.get(str(idx), "")).strip()
        if raw_val in field_lookup:
            resolved.append(field_lookup[raw_val] or "Patient")
        else:
            resolved.append(raw_val or patient.get("full_name") or "Patient")
    return resolved


def resolve_patient_variables(patient, template_variables, variable_count, header_variable_count=0, body_variable_count=None):
    if body_variable_count is None:
        body_variable_count = max(0, variable_count - header_variable_count)

    raw_mapping = template_variables if isinstance(template_variables, dict) else {}
    if header_variable_count > 0:
        header_map = raw_mapping.get("header") if isinstance(raw_mapping.get("header"), dict) else raw_mapping
        body_map = raw_mapping.get("body") if isinstance(raw_mapping.get("body"), dict) else raw_mapping
        return {
            "header": _resolve_var_list(patient, header_map, header_variable_count),
            "body": _resolve_var_list(patient, body_map, body_variable_count),
        }
    return _resolve_var_list(patient, raw_mapping, body_variable_count)


def select_audience(hospital_id, patient_ids=None, segment_id=None, target_department=None, target_tag=None, include_archived=False):
    """Select target patient contacts strictly inside hospital_id."""
    if segment_id:
        return fetch_segment_patients(hospital_id, int(segment_id), opted_in_only=False)

    with db_cursor() as cur:
        if patient_ids:
            if not isinstance(patient_ids, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in patient_ids):
                raise APIError("patient_ids must be a list of integer IDs.", 400)
            placeholders = ", ".join(["%s"] * len(patient_ids))
            archived_clause = "" if include_archived else "AND deleted_at IS NULL"
            cur.execute(
                f"""
                SELECT id, patient_code, full_name, phone_number, department, consent_status, deleted_at
                FROM patients
                WHERE hospital_id = %s AND id IN ({placeholders}) {archived_clause}
                ORDER BY id ASC
                """,
                tuple([hospital_id] + patient_ids),
            )
            return cur.fetchall()

        where_clauses = ["p.hospital_id = %s"]
        if not include_archived:
            where_clauses.append("p.deleted_at IS NULL")
        params = [hospital_id]
        if target_department and target_department.strip().upper() != "ALL":
            where_clauses.append("p.department = %s")
            params.append(target_department.strip())
        if target_tag and target_tag.strip():
            clean_tag = target_tag.strip().lower()
            where_clauses.append(
                "EXISTS (SELECT 1 FROM patient_tags pt WHERE pt.patient_id = p.id AND pt.hospital_id = %s AND pt.tag = %s)"
            )
            params.extend([hospital_id, clean_tag])

        cur.execute(
            f"""
            SELECT p.id, p.patient_code, p.full_name, p.phone_number, p.department, p.consent_status, p.deleted_at
            FROM patients p
            WHERE {' AND '.join(where_clauses)}
            ORDER BY p.id ASC
            """,
            tuple(params),
        )
        return cur.fetchall()


def _classify_patient_eligibility(patient):
    """Return (eligible_bool, delivery_status, reason_key, reason_label)."""
    if patient.get("deleted_at") is not None:
        return False, "skipped_opt_out", "archived", "Patient contact is archived"
    try:
        normalize_phone_number(patient.get("phone_number") or "")
    except APIError:
        return False, "skipped_invalid", "invalid_phone", "Missing or invalid phone number"
    status = patient.get("consent_status")
    if status == "opted_in":
        return True, "pending", None, None
    if status == "opted_out":
        return False, "skipped_opt_out", "unsubscribed", "Skipped: patient is unsubscribed (opted out)"
    return False, "skipped_opt_out", "pending_consent", "Skipped: patient has not opted in yet"


def evaluate_audience_eligibility(hospital_id, patient_ids=None, segment_id=None, target_department=None, target_tag=None):
    """Preview total selected, eligible, and excluded recipients with exact reasons before launch."""
    audience = select_audience(
        hospital_id=hospital_id,
        patient_ids=patient_ids,
        segment_id=segment_id,
        target_department=target_department,
        target_tag=target_tag,
        include_archived=bool(patient_ids),
    )
    reasons = {"unsubscribed": 0, "pending_consent": 0, "archived": 0, "invalid_phone": 0}
    eligible = 0
    excluded = 0
    sample_eligible = []

    for patient in audience:
        ok, _, reason_key, _ = _classify_patient_eligibility(patient)
        if ok:
            eligible += 1
            if len(sample_eligible) < 5:
                sample_eligible.append({
                    "id": patient["id"],
                    "full_name": patient["full_name"],
                    "department": patient.get("department") or "",
                })
        else:
            excluded += 1
            if reason_key in reasons:
                reasons[reason_key] += 1

    return {
        "total_selected": len(audience),
        "eligible_count": eligible,
        "excluded_count": excluded,
        "exclusion_reasons": reasons,
        "sample_eligible": sample_eligible,
    }


def _validate_template_approved(template):
    if template.get("is_archived"):
        raise APIError(
            f"Archived template '{template.get('name')}' cannot be used in campaigns. Restore it first.",
            400,
        )
    if template.get("approval_status") != "APPROVED":
        raise APIError(
            f"Only APPROVED WhatsApp templates can be used in campaigns "
            f"(template '{template.get('name')}' is '{template.get('approval_status')}').",
            400,
        )


def _check_duplicate_schedule(cur, hospital_id, name, template_id, scheduled_at, exclude_campaign_id=None):
    """Prevent accidental duplicate scheduling of the same campaign at the exact same minute."""
    if not scheduled_at:
        return
    params = [hospital_id, name, template_id, scheduled_at, scheduled_at]
    exclude_sql = ""
    if exclude_campaign_id is not None:
        exclude_sql = "AND id != %s"
        params.append(exclude_campaign_id)
    cur.execute(
        f"""
        SELECT id FROM campaigns
        WHERE hospital_id = %s
          AND name = %s
          AND template_id = %s
          AND status IN ('draft', 'pending_approval', 'approved', 'scheduled', 'running')
          AND archived_at IS NULL
          AND scheduled_at IS NOT NULL
          AND ABS(TIMESTAMPDIFF(SECOND, scheduled_at, %s)) < 60
          AND DATE(scheduled_at) = DATE(%s)
          {exclude_sql}
        LIMIT 1
        """,
        tuple(params),
    )
    if cur.fetchone():
        raise APIError(
            "A similar campaign using this template is already scheduled at the same time.",
            409,
        )


def _populate_recipients(cur, campaign_id, audience, template, template_variables):
    header_var_count = int(template.get("header_variable_count") or 0)
    body_var_count = int(template.get("body_variable_count") or template.get("variable_count") or 0)
    eligible = 0
    skipped = 0
    for patient in audience:
        is_eligible, delivery_status, _, reason_label = _classify_patient_eligibility(patient)
        if is_eligible:
            eligible += 1
        else:
            skipped += 1
        rendered_vars = resolve_patient_variables(
            patient,
            template_variables,
            template["variable_count"],
            header_variable_count=header_var_count,
            body_variable_count=body_var_count,
        )
        cur.execute(
            """
            INSERT INTO campaign_recipients
                (campaign_id, patient_id, phone_number, rendered_variables_json,
                 delivery_status, error_message, exclusion_reason)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                campaign_id,
                patient["id"],
                patient["phone_number"] or "",
                json.dumps(rendered_vars),
                delivery_status,
                reason_label,
                reason_label,
            ),
        )
    return eligible, skipped


def create_campaign(hospital_id, data, admin_id):
    """Create a campaign as draft (explicit approval required before dispatch)."""
    name = data["name"].strip()[:160]
    if not name:
        raise APIError("Campaign name cannot be empty.", 400)
    description = (data.get("description") or "").strip() or None
    category = (data.get("category") or "General Hospital Updates").strip()[:80]
    scheduled_timezone = (data.get("scheduled_timezone") or "Asia/Kolkata").strip()[:64]
    template_id = data.get("template_id")
    if not isinstance(template_id, int) or isinstance(template_id, bool):
        try:
            template_id = int(template_id)
        except (TypeError, ValueError) as exc:
            raise APIError("template_id must be a valid integer.", 400) from exc

    template = get_template_by_id(hospital_id, template_id)
    _validate_template_approved(template)

    scheduled_at = parse_scheduled_datetime(data.get("scheduled_at"), require_future=True)
    target_department = (data.get("target_department") or "").strip() or None
    target_tag = (data.get("target_tag") or "").strip() or None
    segment_id = int(data["segment_id"]) if data.get("segment_id") else None
    template_variables = data.get("template_variables") or {}
    patient_ids = data.get("patient_ids")

    audience = select_audience(
        hospital_id=hospital_id,
        patient_ids=patient_ids,
        segment_id=segment_id,
        target_department=target_department,
        target_tag=target_tag,
        include_archived=bool(patient_ids),
    )
    if not audience:
        raise APIError("No patient contacts matched your audience criteria.", 400)

    eligible_count = sum(1 for p in audience if _classify_patient_eligibility(p)[0])
    if eligible_count == 0:
        raise APIError("All selected patients are unsubscribed, pending consent, archived, or have invalid phone numbers.", 400)

    with db_cursor(commit=True) as cur:
        _check_duplicate_schedule(cur, hospital_id, name, template["id"], scheduled_at)
        cur.execute(
            """
            INSERT INTO campaigns
                (hospital_id, name, description, category, template_id, target_department, target_tag, segment_id,
                 template_variables_json, status, scheduled_at, scheduled_timezone,
                 total_recipients, eligible_count, created_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'draft', %s, %s, %s, %s, %s)
            """,
            (
                hospital_id,
                name,
                description,
                category,
                template["id"],
                target_department,
                target_tag,
                segment_id,
                json.dumps(template_variables),
                scheduled_at,
                scheduled_timezone,
                eligible_count,
                eligible_count,
                admin_id,
            ),
        )
        campaign_id = cur.lastrowid
        _, skipped_count = _populate_recipients(cur, campaign_id, audience, template, template_variables)
        cur.execute(
            """
            UPDATE campaigns
            SET skipped_count = %s, excluded_count = %s, queued_count = %s
            WHERE id = %s
            """,
            (skipped_count, skipped_count, eligible_count, campaign_id),
        )
        record_campaign_event(
            cur,
            hospital_id,
            campaign_id,
            admin_id,
            "created",
            f"Draft campaign created ({eligible_count} eligible, {skipped_count} excluded).",
            {"eligible_count": eligible_count, "excluded_count": skipped_count},
        )

    return get_campaign_by_id(hospital_id, campaign_id)


def update_campaign(hospital_id, campaign_id, data, admin_id=None):
    """Edit a draft or pending_approval campaign (strictly blocked once dispatch/scheduling starts)."""
    existing = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    if existing["status"] not in {"draft", "pending_approval"}:
        raise APIError(
            f"Only draft campaigns can be edited (current status: '{existing['status']}').",
            400,
        )

    name = (data.get("name") if "name" in data else existing["name"]).strip()[:160]
    if not name:
        raise APIError("Campaign name cannot be empty.", 400)
    description = (
        (data.get("description") or "").strip() or None
        if "description" in data
        else existing["description"]
    )
    category = (
        (data.get("category") or "General Hospital Updates").strip()[:80]
        if "category" in data
        else (existing.get("category") or "General Hospital Updates")
    )
    scheduled_timezone = (
        (data.get("scheduled_timezone") or "Asia/Kolkata").strip()[:64]
        if "scheduled_timezone" in data
        else (existing.get("scheduled_timezone") or "Asia/Kolkata")
    )
    template_id = int(data["template_id"]) if "template_id" in data else int(existing["template_id"])
    template = get_template_by_id(hospital_id, template_id)
    _validate_template_approved(template)

    scheduled_at = (
        parse_scheduled_datetime(data.get("scheduled_at"), require_future=True)
        if "scheduled_at" in data
        else existing["scheduled_at"]
    )
    template_variables = (
        data.get("template_variables") or {}
        if "template_variables" in data
        else (
            json.loads(existing["template_variables_json"])
            if isinstance(existing.get("template_variables_json"), str)
            else (existing.get("template_variables_json") or {})
        )
    )
    target_department = data.get("target_department", existing["target_department"])
    target_tag = data.get("target_tag", existing["target_tag"])
    segment_id = int(data["segment_id"]) if data.get("segment_id") else (None if "segment_id" in data else existing.get("segment_id"))

    rebuild_audience = any(k in data for k in ("patient_ids", "segment_id", "target_department", "target_tag", "template_id", "template_variables"))
    with db_cursor(commit=True) as cur:
        _check_duplicate_schedule(cur, hospital_id, name, template["id"], scheduled_at, exclude_campaign_id=campaign_id)
        cur.execute(
            """
            UPDATE campaigns
            SET name = %s, description = %s, category = %s, template_id = %s, target_department = %s,
                target_tag = %s, segment_id = %s, template_variables_json = %s,
                scheduled_at = %s, scheduled_timezone = %s
            WHERE id = %s AND hospital_id = %s
            """,
            (
                name,
                description,
                category,
                template["id"],
                target_department,
                target_tag,
                segment_id,
                json.dumps(template_variables),
                scheduled_at,
                scheduled_timezone,
                campaign_id,
                hospital_id,
            ),
        )
        if rebuild_audience:
            audience = select_audience(
                hospital_id=hospital_id,
                patient_ids=data.get("patient_ids"),
                segment_id=segment_id,
                target_department=target_department,
                target_tag=target_tag,
                include_archived=bool(data.get("patient_ids")),
            )
            eligible = sum(1 for p in audience if _classify_patient_eligibility(p)[0])
            if eligible == 0:
                raise APIError("Updated audience has zero eligible subscribed recipients.", 400)
            cur.execute("DELETE FROM campaign_recipients WHERE campaign_id = %s", (campaign_id,))
            _, skipped = _populate_recipients(cur, campaign_id, audience, template, template_variables)
            cur.execute(
                """
                UPDATE campaigns
                SET total_recipients = %s, eligible_count = %s, skipped_count = %s, excluded_count = %s, queued_count = %s
                WHERE id = %s
                """,
                (eligible, eligible, skipped, skipped, eligible, campaign_id),
            )
        record_campaign_event(cur, hospital_id, campaign_id, admin_id, "updated", "Draft campaign updated.")

    return get_campaign_by_id(hospital_id, campaign_id)


def duplicate_campaign(hospital_id, campaign_id, admin_id):
    """Clone an existing campaign cleanly as a fresh draft (never duplicates schedule)."""
    orig = get_campaign_by_id(hospital_id, campaign_id, include_recipients=True)
    raw_vars = orig.get("template_variables_json")
    vars_dict = json.loads(raw_vars) if isinstance(raw_vars, str) else (raw_vars or {})
    patient_ids = [r["patient_id"] for r in orig.get("recipients", [])] if not orig.get("segment_id") else None
    cloned = create_campaign(
        hospital_id,
        {
            "name": f"{orig['name'][:145]} (Copy)",
            "description": orig.get("description"),
            "category": orig.get("category") or "General Hospital Updates",
            "template_id": int(orig["template_id"]),
            "segment_id": orig.get("segment_id"),
            "target_department": orig.get("target_department"),
            "target_tag": orig.get("target_tag"),
            "template_variables": vars_dict,
            "patient_ids": patient_ids if patient_ids else None,
        },
        admin_id=admin_id,
    )
    with db_cursor(commit=True) as cur:
        record_campaign_event(
            cur,
            hospital_id,
            cloned["id"],
            admin_id,
            "duplicated",
            f"Duplicated from campaign #{campaign_id}.",
        )
    return get_campaign_by_id(hospital_id, cloned["id"])


def approve_campaign(hospital_id, campaign_id, admin_id):
    """Explicitly approve a draft campaign so it may be dispatched immediately or on schedule."""
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    if campaign["status"] not in {"draft", "pending_approval"}:
        raise APIError(f"Campaign with status '{campaign['status']}' cannot be approved.", 400)
    if campaign.get("template_is_archived") or campaign["template_approval_status"] != "APPROVED":
        raise APIError("Campaign template must be active and APPROVED before campaign approval.", 400)
    if int(campaign["total_recipients"] or 0) <= 0:
        raise APIError("Campaign must have at least one eligible subscribed recipient.", 400)

    next_status = "scheduled" if campaign.get("scheduled_at") else "approved"
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE campaigns
            SET status = %s,
                approved_by = %s,
                approved_at = UTC_TIMESTAMP()
            WHERE id = %s AND hospital_id = %s AND status IN ('draft', 'pending_approval')
            """,
            (next_status, admin_id, campaign_id, hospital_id),
        )
        msg = (
            f"Campaign approved and scheduled for {campaign['scheduled_at']} UTC."
            if next_status == "scheduled"
            else "Campaign approved for immediate dispatch."
        )
        record_campaign_event(cur, hospital_id, campaign_id, admin_id, next_status, msg)
    return get_campaign_by_id(hospital_id, campaign_id)


def preview_campaign(hospital_id, campaign_id):
    """Return rendered message preview using the first eligible recipient."""
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=True)
    sample_rec = next(
        (r for r in campaign.get("recipients", []) if r["delivery_status"] in {"pending", "queued", "sent", "delivered", "read", "simulated"}),
        None,
    )
    header_vars = []
    body_vars = []
    if sample_rec:
        raw = sample_rec.get("rendered_variables_json")
        parsed = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(parsed, dict):
            header_vars = parsed.get("header") or []
            body_vars = parsed.get("body") or []
        elif isinstance(parsed, list):
            body_vars = parsed

    return {
        "campaign_id": campaign["id"],
        "name": campaign["name"],
        "status": campaign["status"],
        "eligible_count": int(campaign.get("eligible_count") or campaign["total_recipients"] or 0),
        "skipped_count": int(campaign.get("skipped_opt_out_count") or 0),
        "excluded_count": int(campaign.get("excluded_count") or campaign.get("skipped_opt_out_count") or 0),
        "sample_patient": sample_rec.get("patient_name") if sample_rec else None,
        "rendered": {
            "header": render_template_text(campaign.get("template_header"), header_vars),
            "body": render_template_text(campaign.get("template_body"), body_vars),
            "footer": campaign.get("template_footer") or "",
        },
    }


def list_campaigns(
    hospital_id,
    status=None,
    category=None,
    date_from=None,
    date_to=None,
    include_archived=False,
    search=None,
    page=1,
    limit=25,
    offset=0,
):
    where_clauses = ["c.hospital_id = %s"]
    params = [hospital_id]
    if not include_archived:
        where_clauses.append("c.archived_at IS NULL")
    if status:
        where_clauses.append("c.status = %s")
        params.append(status.strip().lower())
    if category:
        where_clauses.append("c.category = %s")
        params.append(category.strip())
    if date_from:
        where_clauses.append("DATE(c.created_at) >= %s")
        params.append(date_from.strip())
    if date_to:
        where_clauses.append("DATE(c.created_at) <= %s")
        params.append(date_to.strip())
    if search:
        term = f"%{search.strip()}%"
        where_clauses.append("(c.name LIKE %s OR t.name LIKE %s OR c.category LIKE %s)")
        params.extend([term, term, term])

    where_sql = f"WHERE {' AND '.join(where_clauses)}"
    with db_cursor() as cur:
        cur.execute(
            f"SELECT COUNT(*) AS total FROM campaigns c JOIN whatsapp_templates t ON c.template_id = t.id {where_sql}",
            tuple(params),
        )
        total = cur.fetchone()["total"]

        cur.execute(
            f"""
            SELECT c.*, t.name AS template_name, t.category AS template_category,
                   t.language_code AS template_language, t.approval_status AS template_approval_status,
                   ps.name AS segment_name
            FROM campaigns c
            JOIN whatsapp_templates t ON c.template_id = t.id
            LEFT JOIN patient_segments ps ON c.segment_id = ps.id
            {where_sql}
            ORDER BY c.id DESC
            LIMIT %s OFFSET %s
            """,
            tuple(params + [limit, offset]),
        )
        rows = cur.fetchall()

    return {
        "campaigns": rows,
        "pagination": {
            "page": page,
            "limit": limit,
            "total": total,
            "total_pages": max(1, (total + limit - 1) // limit),
        },
    }


def _safe_rate(numerator, denominator):
    if not denominator:
        return 0.0
    return round(min(100.0, max(0.0, (numerator / denominator) * 100.0)), 2)


def get_campaign_by_id(hospital_id, campaign_id, include_recipients=True):
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT c.*, t.name AS template_name, t.category AS template_category,
                   t.language_code AS template_language, t.body_text AS template_body,
                   t.header_text AS template_header, t.footer_text AS template_footer,
                   t.approval_status AS template_approval_status,
                   t.is_archived AS template_is_archived,
                   t.header_variable_count AS template_header_variable_count,
                   t.body_variable_count AS template_body_variable_count,
                   ps.name AS segment_name
            FROM campaigns c
            JOIN whatsapp_templates t ON c.template_id = t.id
            LEFT JOIN patient_segments ps ON c.segment_id = ps.id
            WHERE c.id = %s AND c.hospital_id = %s
            """,
            (campaign_id, hospital_id),
        )
        campaign = cur.fetchone()
        if not campaign:
            raise APIError("Campaign not found.", 404)

        sent = int(campaign.get("sent_count") or 0)
        delivered = int(campaign.get("delivered_count") or 0)
        read = int(campaign.get("read_count") or 0)
        failed = int(campaign.get("failed_count") or 0)
        campaign["delivery_rate"] = _safe_rate(delivered, sent)
        campaign["read_rate"] = _safe_rate(read, max(delivered, read, sent))
        campaign["failure_rate"] = _safe_rate(failed, sent + failed)

        if include_recipients:
            cur.execute(
                """
                SELECT cr.*, p.full_name AS patient_name, p.department, p.consent_status,
                       p.deleted_at AS patient_deleted_at,
                       dj.attempts AS job_attempts, dj.max_attempts AS job_max_attempts,
                       dj.is_permanent_error AS job_is_permanent,
                       dj.is_ambiguous AS job_is_ambiguous
                FROM campaign_recipients cr
                JOIN patients p ON cr.patient_id = p.id
                LEFT JOIN dispatch_jobs dj ON dj.campaign_id = cr.campaign_id AND dj.recipient_id = cr.id
                WHERE cr.campaign_id = %s
                ORDER BY cr.id ASC
                """,
                (campaign_id,),
            )
            recipients = cur.fetchall()
            campaign["recipients"] = recipients
            campaign["skipped_opt_out_count"] = sum(
                1 for r in recipients if r["delivery_status"] in {"skipped_opt_out", "skipped_invalid"}
            )
            campaign["failed_retryable_count"] = sum(
                1 for r in recipients if r["delivery_status"] == "failed" and not r.get("job_is_permanent")
            )
            campaign["failed_permanent_count"] = sum(
                1 for r in recipients if r["delivery_status"] == "failed" and r.get("job_is_permanent")
            )
            campaign["pending_count"] = sum(
                1 for r in recipients if r["delivery_status"] == "pending"
            )
            cur.execute(
                """
                SELECT e.id, e.event_type, e.message, e.metadata_json, e.created_at,
                       a.full_name AS actor_name
                FROM campaign_events e
                LEFT JOIN admins a ON e.actor_id = a.id
                WHERE e.hospital_id = %s AND e.campaign_id = %s
                ORDER BY e.id DESC
                LIMIT 50
                """,
                (hospital_id, campaign_id),
            )
            campaign["events"] = cur.fetchall()
    return campaign


def refresh_campaign_counters(cur, campaign_id):
    """Kept for webhook_service compatibility — updates full queue & delivery counters."""
    refresh_campaign_queue_counters(cur, campaign_id)


def _claim_campaign_for_dispatch(hospital_id, campaign_id):
    claim_token = uuid.uuid4().hex
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE campaigns
            SET status = 'running',
                claim_token = %s,
                claimed_at = UTC_TIMESTAMP(),
                started_at = COALESCE(started_at, NOW()),
                paused_at = NULL
            WHERE id = %s
              AND hospital_id = %s
              AND status IN ('approved', 'scheduled', 'paused')
              AND claim_token IS NULL
            """,
            (claim_token, campaign_id, hospital_id),
        )
        claimed = cur.rowcount == 1
        if claimed:
            record_campaign_event(cur, hospital_id, campaign_id, None, "started", "Campaign dispatch started.")

    if not claimed:
        current = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
        if current["status"] in {"draft", "pending_approval"}:
            raise APIError("Campaign must be explicitly approved before dispatching.", 400)
        raise APIError(
            f"Campaign cannot be dispatched right now (current status: '{current['status']}').",
            409,
        )
    return claim_token


def dispatch_campaign(hospital_id, campaign_id):
    """Atomically claim campaign, enqueue durable MySQL dispatch_jobs, and process batch."""
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    if campaign.get("template_is_archived") or campaign["template_approval_status"] != "APPROVED":
        raise APIError(
            f"Cannot dispatch campaign: template '{campaign['template_name']}' must be active and 'APPROVED'.",
            400,
        )

    # In live mode, require a verified Meta WhatsApp connection before dispatching.
    if not _is_simulated_mode():
        wa_status = get_hospital_whatsapp_status(hospital_id)
        if wa_status["source"] == "hospital" and wa_status["connection_status"] != "connected":
            raise APIError(
                "Verify your hospital's WhatsApp connection (status must be Connected) before dispatching live campaigns.",
                400,
            )

    claim_token = _claim_campaign_for_dispatch(hospital_id, campaign_id)
    try:
        enqueue_campaign_jobs(hospital_id, campaign_id)
        for _ in range(100):
            # Stop processing immediately if campaign was paused or cancelled concurrently
            with db_cursor() as cur:
                cur.execute("SELECT status FROM campaigns WHERE id = %s AND hospital_id = %s", (campaign_id, hospital_id))
                st = (cur.fetchone() or {}).get("status")
            if st != "running":
                break
            res = process_dispatch_queue(batch_size=50, hospital_id=hospital_id, campaign_id=campaign_id)
            if res["processed"] == 0:
                break
    except Exception:
        logger.exception("Unexpected error dispatching campaign %s; releasing claim lock.", campaign_id)
        with db_cursor(commit=True) as cur:
            refresh_campaign_queue_counters(cur, campaign_id)
            cur.execute(
                "UPDATE campaigns SET claim_token = NULL, claimed_at = NULL WHERE id = %s AND claim_token = %s",
                (campaign_id, claim_token),
            )
        raise
    finally:
        # Always release campaign-level lock after batch completes so pause/resume/scheduler can act safely
        with db_cursor(commit=True) as cur:
            cur.execute(
                "UPDATE campaigns SET claim_token = NULL, claimed_at = NULL WHERE id = %s AND claim_token = %s",
                (campaign_id, claim_token),
            )

    return get_campaign_by_id(hospital_id, campaign_id)


def dispatch_campaign_in_background(app, hospital_id, campaign_id):
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    if campaign["status"] in {"draft", "pending_approval"}:
        raise APIError("Campaign must be explicitly approved before dispatching.", 400)
    if campaign["status"] not in {"approved", "scheduled", "paused"} or campaign.get("claim_token"):
        raise APIError(f"Campaign cannot be dispatched right now (current status: '{campaign['status']}').", 409)

    def _runner():
        with app.app_context():
            try:
                dispatch_campaign(hospital_id, campaign_id)
            except APIError as exc:
                logger.info("Background dispatch skipped for campaign %s: %s", campaign_id, exc.message)
            except Exception as exc:
                logger.exception("Background dispatch failed for campaign %s: %s", campaign_id, exc)

    threading.Thread(target=_runner, name=f"campaign-dispatch-{campaign_id}", daemon=True).start()
    return campaign


def pause_campaign(hospital_id, campaign_id, admin_id=None):
    """Pause an approved, scheduled, or running campaign (stops further claims immediately)."""
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE campaigns
            SET status = 'paused', paused_at = UTC_TIMESTAMP(), claim_token = NULL, claimed_at = NULL
            WHERE id = %s
              AND hospital_id = %s
              AND status IN ('approved', 'scheduled', 'running')
            """,
            (campaign_id, hospital_id),
        )
        updated = cur.rowcount == 1
        if updated:
            record_campaign_event(cur, hospital_id, campaign_id, admin_id, "paused", "Campaign paused by user.")
    if not updated:
        campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
        raise APIError(f"Campaign in status '{campaign['status']}' cannot be paused.", 400)
    return get_campaign_by_id(hospital_id, campaign_id)


def resume_campaign(hospital_id, campaign_id, admin_id=None):
    """Resume a paused campaign back to 'approved' (or 'scheduled' if future time remains)."""
    existing = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    if existing["status"] != "paused":
        raise APIError(f"Only paused campaigns can be resumed (current status: '{existing['status']}').", 400)
    sched = existing.get("scheduled_at")
    is_future = bool(sched and sched > datetime.utcnow())
    next_status = "scheduled" if is_future else "approved"
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE campaigns
            SET status = %s, paused_at = NULL, claim_token = NULL, claimed_at = NULL
            WHERE id = %s AND hospital_id = %s AND status = 'paused'
            """,
            (next_status, campaign_id, hospital_id),
        )
        record_campaign_event(
            cur,
            hospital_id,
            campaign_id,
            admin_id,
            "resumed",
            f"Campaign resumed ({next_status}).",
        )
    return get_campaign_by_id(hospital_id, campaign_id)


def cancel_campaign(hospital_id, campaign_id, admin_id=None):
    """Cancel draft/approved/scheduled/paused/running campaign and cancel unsent queued jobs."""
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE campaigns
            SET status = 'cancelled',
                cancelled_at = UTC_TIMESTAMP(),
                claim_token = NULL,
                claimed_at = NULL
            WHERE id = %s
              AND hospital_id = %s
              AND status IN ('draft', 'pending_approval', 'approved', 'scheduled', 'paused', 'running')
            """,
            (campaign_id, hospital_id),
        )
        updated = cur.rowcount == 1
        if updated:
            cancelled_jobs = cancel_pending_jobs(cur, campaign_id)
            record_campaign_event(
                cur,
                hospital_id,
                campaign_id,
                admin_id,
                "cancelled",
                f"Campaign cancelled ({cancelled_jobs} queued job(s) stopped; already accepted sends preserved).",
            )
    if not updated:
        campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
        raise APIError(f"Campaign in status '{campaign['status']}' cannot be cancelled.", 400)
    return get_campaign_by_id(hospital_id, campaign_id)


def retry_campaign_failed(hospital_id, campaign_id, admin_id=None, recipient_ids=None):
    """Re-queue eligible failed messages for a campaign after rechecking consent & template."""
    summary = retry_failed_jobs(hospital_id, campaign_id, recipient_ids=recipient_ids)
    with db_cursor(commit=True) as cur:
        record_campaign_event(
            cur,
            hospital_id,
            campaign_id,
            admin_id,
            "retried",
            f"Retry requested: {summary['retried_count']} re-queued, {summary['skipped_unsubscribed_count']} unsubscribed skipped, {summary['skipped_permanent_count']} permanent skipped.",
            summary,
        )
    return {"campaign": get_campaign_by_id(hospital_id, campaign_id), **summary}


def set_campaign_archived(hospital_id, campaign_id, archived=True, admin_id=None):
    """Archive or restore completed, failed, cancelled, or draft campaigns."""
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    if archived and campaign["status"] in {"running", "scheduled"}:
        raise APIError("Cancel or complete a running/scheduled campaign before archiving.", 400)
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE campaigns
            SET archived_at = %s
            WHERE id = %s AND hospital_id = %s
            """,
            (datetime.utcnow() if archived else None, campaign_id, hospital_id),
        )
        record_campaign_event(
            cur,
            hospital_id,
            campaign_id,
            admin_id,
            "archived" if archived else "restored",
            "Campaign archived." if archived else "Campaign restored from archive.",
        )
    return get_campaign_by_id(hospital_id, campaign_id)


def delete_campaign(hospital_id, campaign_id):
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    if campaign["status"] not in {"draft", "cancelled"}:
        raise APIError("Only draft or cancelled campaigns can be deleted.", 409)
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM campaigns WHERE id = %s AND hospital_id = %s", (campaign_id, hospital_id))
