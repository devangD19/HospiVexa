from datetime import datetime, timezone
import json
import logging
import threading
import uuid

from database.db import db_cursor
from services.dispatch_queue_service import (
    enqueue_campaign_jobs,
    process_dispatch_queue,
    refresh_campaign_queue_counters,
)
from services.errors import APIError
from services.segment_service import fetch_segment_patients
from services.template_service import get_template_by_id, render_template_text

logger = logging.getLogger(__name__)


def parse_scheduled_datetime(value):
    """Parse an ISO-8601 datetime string into naive UTC MySQL DATETIME."""
    if not value:
        return None
    clean = str(value).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc)
        return dt.replace(tzinfo=None)
    except ValueError as exc:
        raise APIError(
            "Invalid scheduled_at datetime format. Use ISO format such as 2026-12-20T10:30:00Z.",
            400,
        ) from exc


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


def select_audience(hospital_id, patient_ids=None, segment_id=None, target_department=None, target_tag=None):
    """Select active target patient contacts strictly inside hospital_id."""
    if segment_id:
        return fetch_segment_patients(hospital_id, int(segment_id), opted_in_only=False)

    with db_cursor() as cur:
        if patient_ids:
            if not isinstance(patient_ids, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in patient_ids):
                raise APIError("patient_ids must be a list of integer IDs.", 400)
            placeholders = ", ".join(["%s"] * len(patient_ids))
            cur.execute(
                f"""
                SELECT id, patient_code, full_name, phone_number, department, consent_status
                FROM patients
                WHERE hospital_id = %s AND id IN ({placeholders}) AND deleted_at IS NULL
                ORDER BY id ASC
                """,
                tuple([hospital_id] + patient_ids),
            )
            return cur.fetchall()

        where_clauses = ["p.hospital_id = %s", "p.deleted_at IS NULL", "p.consent_status = 'opted_in'"]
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
            SELECT p.id, p.patient_code, p.full_name, p.phone_number, p.department, p.consent_status
            FROM patients p
            WHERE {' AND '.join(where_clauses)}
            ORDER BY p.id ASC
            """,
            tuple(params),
        )
        return cur.fetchall()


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


def _populate_recipients(cur, campaign_id, audience, template, template_variables):
    header_var_count = int(template.get("header_variable_count") or 0)
    body_var_count = int(template.get("body_variable_count") or template.get("variable_count") or 0)
    eligible = 0
    skipped = 0
    for patient in audience:
        is_opted_in = patient["consent_status"] == "opted_in"
        if is_opted_in:
            eligible += 1
        else:
            skipped += 1
        delivery_status = "pending" if is_opted_in else "skipped_opt_out"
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
                (campaign_id, patient_id, phone_number, rendered_variables_json, delivery_status, error_message)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                campaign_id,
                patient["id"],
                patient["phone_number"],
                json.dumps(rendered_vars),
                delivery_status,
                None if is_opted_in else f"Skipped: consent status is '{patient['consent_status']}'",
            ),
        )
    return eligible, skipped


def create_campaign(hospital_id, data, admin_id):
    """Create a campaign as draft (explicit approval required before dispatch)."""
    name = data["name"].strip()[:160]
    if not name:
        raise APIError("Campaign name cannot be empty.", 400)
    description = (data.get("description") or "").strip() or None
    template_id = data.get("template_id")
    if not isinstance(template_id, int) or isinstance(template_id, bool):
        try:
            template_id = int(template_id)
        except (TypeError, ValueError) as exc:
            raise APIError("template_id must be a valid integer.", 400) from exc

    template = get_template_by_id(hospital_id, template_id)
    _validate_template_approved(template)

    scheduled_at = parse_scheduled_datetime(data.get("scheduled_at"))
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
    )
    if not audience:
        raise APIError("No eligible opted-in patient contacts matched your audience criteria.", 400)

    eligible_count = sum(1 for p in audience if p["consent_status"] == "opted_in")
    if eligible_count == 0:
        raise APIError("All selected patients have opted out or have pending consent.", 400)

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO campaigns
                (hospital_id, name, description, template_id, target_department, target_tag, segment_id,
                 template_variables_json, status, scheduled_at, total_recipients, created_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'draft', %s, %s, %s)
            """,
            (
                hospital_id,
                name,
                description,
                template["id"],
                target_department,
                target_tag,
                segment_id,
                json.dumps(template_variables),
                scheduled_at,
                eligible_count,
                admin_id,
            ),
        )
        campaign_id = cur.lastrowid
        _, skipped_count = _populate_recipients(cur, campaign_id, audience, template, template_variables)
        cur.execute(
            "UPDATE campaigns SET skipped_count = %s, queued_count = %s WHERE id = %s",
            (skipped_count, eligible_count, campaign_id),
        )

    return get_campaign_by_id(hospital_id, campaign_id)


def update_campaign(hospital_id, campaign_id, data):
    """Edit a draft or pending_approval campaign."""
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
    template_id = int(data["template_id"]) if "template_id" in data else int(existing["template_id"])
    template = get_template_by_id(hospital_id, template_id)
    _validate_template_approved(template)

    scheduled_at = (
        parse_scheduled_datetime(data.get("scheduled_at"))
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
    segment_id = int(data["segment_id"]) if data.get("segment_id") else existing.get("segment_id")

    rebuild_audience = any(k in data for k in ("patient_ids", "segment_id", "target_department", "target_tag", "template_id", "template_variables"))
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE campaigns
            SET name = %s, description = %s, template_id = %s, target_department = %s,
                target_tag = %s, segment_id = %s, template_variables_json = %s, scheduled_at = %s
            WHERE id = %s AND hospital_id = %s
            """,
            (
                name,
                description,
                template["id"],
                target_department,
                target_tag,
                segment_id,
                json.dumps(template_variables),
                scheduled_at,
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
            )
            eligible = sum(1 for p in audience if p["consent_status"] == "opted_in")
            if eligible == 0:
                raise APIError("Updated audience has zero eligible opted-in recipients.", 400)
            cur.execute("DELETE FROM campaign_recipients WHERE campaign_id = %s", (campaign_id,))
            _, skipped = _populate_recipients(cur, campaign_id, audience, template, template_variables)
            cur.execute(
                "UPDATE campaigns SET total_recipients = %s, skipped_count = %s, queued_count = %s WHERE id = %s",
                (eligible, skipped, eligible, campaign_id),
            )

    return get_campaign_by_id(hospital_id, campaign_id)


def duplicate_campaign(hospital_id, campaign_id, admin_id):
    """Clone an existing campaign cleanly as a fresh draft."""
    orig = get_campaign_by_id(hospital_id, campaign_id, include_recipients=True)
    raw_vars = orig.get("template_variables_json")
    vars_dict = json.loads(raw_vars) if isinstance(raw_vars, str) else (raw_vars or {})
    patient_ids = [r["patient_id"] for r in orig.get("recipients", [])] if not orig.get("segment_id") else None
    return create_campaign(
        hospital_id,
        {
            "name": f"{orig['name'][:145]} (Copy)",
            "description": orig.get("description"),
            "template_id": int(orig["template_id"]),
            "segment_id": orig.get("segment_id"),
            "target_department": orig.get("target_department"),
            "target_tag": orig.get("target_tag"),
            "template_variables": vars_dict,
            "patient_ids": patient_ids if patient_ids else None,
        },
        admin_id=admin_id,
    )


def approve_campaign(hospital_id, campaign_id, admin_id):
    """Explicitly approve a draft campaign so it may be dispatched immediately or on schedule."""
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    if campaign["status"] not in {"draft", "pending_approval"}:
        raise APIError(f"Campaign with status '{campaign['status']}' cannot be approved.", 400)
    if campaign["template_approval_status"] != "APPROVED":
        raise APIError("Campaign template must be APPROVED before campaign approval.", 400)
    if int(campaign["total_recipients"] or 0) <= 0:
        raise APIError("Campaign must have at least one eligible opted-in recipient.", 400)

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
    return get_campaign_by_id(hospital_id, campaign_id)


def preview_campaign(hospital_id, campaign_id):
    """Return rendered message preview using the first eligible recipient."""
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=True)
    sample_rec = next(
        (r for r in campaign.get("recipients", []) if r["delivery_status"] in {"pending", "queued", "sent", "delivered", "read"}),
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
        "eligible_count": int(campaign["total_recipients"] or 0),
        "skipped_count": int(campaign.get("skipped_opt_out_count") or 0),
        "excluded_count": int(campaign.get("skipped_opt_out_count") or 0),
        "sample_patient": sample_rec.get("patient_name") if sample_rec else None,
        "rendered": {
            "header": render_template_text(campaign.get("template_header"), header_vars),
            "body": render_template_text(campaign.get("template_body"), body_vars),
            "footer": campaign.get("template_footer") or "",
        },
    }


def list_campaigns(hospital_id, status=None, search=None, page=1, limit=25, offset=0):
    where_clauses = ["c.hospital_id = %s"]
    params = [hospital_id]
    if status:
        where_clauses.append("c.status = %s")
        params.append(status.strip().lower())
    if search:
        term = f"%{search.strip()}%"
        where_clauses.append("(c.name LIKE %s OR t.name LIKE %s)")
        params.extend([term, term])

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


def get_campaign_by_id(hospital_id, campaign_id, include_recipients=True):
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT c.*, t.name AS template_name, t.category AS template_category,
                   t.language_code AS template_language, t.body_text AS template_body,
                   t.header_text AS template_header, t.footer_text AS template_footer,
                   t.approval_status AS template_approval_status,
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

        if include_recipients:
            cur.execute(
                """
                SELECT cr.*, p.full_name AS patient_name, p.department, p.consent_status, p.deleted_at AS patient_deleted_at
                FROM campaign_recipients cr
                JOIN patients p ON cr.patient_id = p.id
                WHERE cr.campaign_id = %s
                ORDER BY cr.id ASC
                """,
                (campaign_id,),
            )
            recipients = cur.fetchall()
            campaign["recipients"] = recipients
            campaign["skipped_opt_out_count"] = sum(
                1 for r in recipients if r["delivery_status"] == "skipped_opt_out"
            )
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
                started_at = COALESCE(started_at, NOW())
            WHERE id = %s
              AND hospital_id = %s
              AND status IN ('approved', 'scheduled', 'paused')
              AND claim_token IS NULL
            """,
            (claim_token, campaign_id, hospital_id),
        )
        claimed = cur.rowcount == 1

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
    if campaign["template_approval_status"] != "APPROVED":
        raise APIError(
            f"Cannot dispatch campaign: template '{campaign['template_name']}' is "
            f"'{campaign['template_approval_status']}', not 'APPROVED'.",
            400,
        )

    claim_token = _claim_campaign_for_dispatch(hospital_id, campaign_id)
    try:
        enqueue_campaign_jobs(hospital_id, campaign_id)
        # Process available jobs in batches through atomic FOR UPDATE SKIP LOCKED claiming
        for _ in range(100):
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


def cancel_campaign(hospital_id, campaign_id):
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE campaigns
            SET status = 'cancelled'
            WHERE id = %s
              AND hospital_id = %s
              AND status IN ('draft', 'pending_approval', 'approved', 'scheduled', 'paused')
              AND claim_token IS NULL
            """,
            (campaign_id, hospital_id),
        )
        updated = cur.rowcount == 1
    if not updated:
        campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
        raise APIError(f"Campaign in status '{campaign['status']}' cannot be cancelled.", 400)
    return get_campaign_by_id(hospital_id, campaign_id)


def delete_campaign(hospital_id, campaign_id):
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    if campaign["status"] not in {"draft", "cancelled"}:
        raise APIError("Only draft or cancelled campaigns can be deleted.", 409)
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM campaigns WHERE id = %s AND hospital_id = %s", (campaign_id, hospital_id))
