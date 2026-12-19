from datetime import datetime, timezone
import json
import logging
import threading
import time
import uuid

from flask import current_app, has_app_context
from config.settings import Config
from database.db import db_cursor
from services.errors import APIError
from services.template_service import get_template_by_id
from services.whatsapp_service import send_template_message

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
    """Build ordered template parameter structure for a specific patient.

    If header_variable_count > 0, returns a dict {'header': [...], 'body': [...]}.
    Otherwise returns a flat list [...] for backward compatibility.
    """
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


def _unpack_rendered_variables(raw_vars):
    """Return (header_params, body_params) from stored rendered_variables_json."""
    if isinstance(raw_vars, str):
        try:
            parsed = json.loads(raw_vars)
        except json.JSONDecodeError:
            parsed = []
    else:
        parsed = raw_vars

    if isinstance(parsed, dict):
        return list(parsed.get("header") or []), list(parsed.get("body") or [])
    if isinstance(parsed, list):
        return [], parsed
    return [], []


def select_audience(hospital_id, patient_ids=None, target_department=None, target_tag=None):
    """Select active (non-deleted) target patient contacts strictly inside hospital_id."""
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

        where_clauses = ["hospital_id = %s", "deleted_at IS NULL", "consent_status = 'opted_in'"]
        params = [hospital_id]
        if target_department and target_department.strip().upper() != "ALL":
            where_clauses.append("department = %s")
            params.append(target_department.strip())
        if target_tag and target_tag.strip():
            where_clauses.append("tags LIKE %s")
            params.append(f"%{target_tag.strip()}%")

        cur.execute(
            f"""
            SELECT id, patient_code, full_name, phone_number, department, consent_status
            FROM patients
            WHERE {' AND '.join(where_clauses)}
            ORDER BY id ASC
            """,
            tuple(params),
        )
        return cur.fetchall()


def _validate_template_approved(template):
    if template.get("approval_status") != "APPROVED":
        raise APIError(
            f"Only APPROVED WhatsApp templates can be used in campaigns "
            f"(template '{template.get('name')}' is '{template.get('approval_status')}').",
            400,
        )


def create_campaign(hospital_id, data, admin_id):
    """Create a campaign scoped strictly to hospital_id."""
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
    status = "scheduled" if scheduled_at else "draft"

    target_department = (data.get("target_department") or "").strip() or None
    target_tag = (data.get("target_tag") or "").strip() or None
    template_variables = data.get("template_variables") or {}
    patient_ids = data.get("patient_ids")

    audience = select_audience(
        hospital_id=hospital_id,
        patient_ids=patient_ids,
        target_department=target_department,
        target_tag=target_tag,
    )
    if not audience:
        raise APIError(
            "No eligible opted-in patient contacts matched your campaign audience criteria.",
            400,
        )

    eligible_count = sum(1 for p in audience if p["consent_status"] == "opted_in")
    if eligible_count == 0:
        raise APIError("All selected patients have opted out or have not opted in.", 400)

    header_var_count = int(template.get("header_variable_count") or 0)
    body_var_count = int(template.get("body_variable_count") or template.get("variable_count") or 0)

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO campaigns
                (hospital_id, name, description, template_id, target_department, target_tag,
                 template_variables_json, status, scheduled_at, total_recipients, created_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                hospital_id,
                name,
                description,
                template["id"],
                target_department,
                target_tag,
                json.dumps(template_variables),
                status,
                scheduled_at,
                eligible_count,
                admin_id,
            ),
        )
        campaign_id = cur.lastrowid

        for patient in audience:
            is_opted_in = patient["consent_status"] == "opted_in"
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

    return get_campaign_by_id(hospital_id, campaign_id)


def list_campaigns(hospital_id, status=None, search=None, page=1, limit=25, offset=0):
    """List campaigns strictly scoped to hospital_id."""
    where_clauses = ["c.hospital_id = %s"]
    params = [hospital_id]

    if status:
        where_clauses.append("c.status = %s")
        params.append(status.strip().lower())
    if search:
        term = f"%{search.strip()}%"
        where_clauses.append("(c.name LIKE %s OR t.name LIKE %s)")
        params.extend([term, term])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    with db_cursor() as cur:
        cur.execute(
            f"""
            SELECT COUNT(*) AS total
            FROM campaigns c
            JOIN whatsapp_templates t ON c.template_id = t.id
            {where_sql}
            """,
            tuple(params),
        )
        total = cur.fetchone()["total"]

        cur.execute(
            f"""
            SELECT c.*, t.name AS template_name, t.category AS template_category,
                   t.language_code AS template_language, t.approval_status AS template_approval_status
            FROM campaigns c
            JOIN whatsapp_templates t ON c.template_id = t.id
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
    """Fetch a campaign and its recipients strictly within hospital_id."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT c.*, t.name AS template_name, t.category AS template_category,
                   t.language_code AS template_language, t.body_text AS template_body,
                   t.header_text AS template_header, t.footer_text AS template_footer,
                   t.approval_status AS template_approval_status,
                   t.header_variable_count AS template_header_variable_count,
                   t.body_variable_count AS template_body_variable_count
            FROM campaigns c
            JOIN whatsapp_templates t ON c.template_id = t.id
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
    """Recompute accurate aggregate counts on campaigns from campaign_recipients."""
    cur.execute(
        """
        SELECT
            SUM(delivery_status IN ('sent', 'delivered', 'read')) AS sent_count,
            SUM(delivery_status IN ('delivered', 'read')) AS delivered_count,
            SUM(delivery_status = 'read') AS read_count,
            SUM(delivery_status = 'failed') AS failed_count
        FROM campaign_recipients
        WHERE campaign_id = %s
        """,
        (campaign_id,),
    )
    counts = cur.fetchone() or {}
    cur.execute(
        """
        UPDATE campaigns
        SET sent_count = %s,
            delivered_count = %s,
            read_count = %s,
            failed_count = %s
        WHERE id = %s
        """,
        (
            int(counts.get("sent_count") or 0),
            int(counts.get("delivered_count") or 0),
            int(counts.get("read_count") or 0),
            int(counts.get("failed_count") or 0),
            campaign_id,
        ),
    )


def _claim_campaign_for_dispatch(hospital_id, campaign_id):
    """Atomically claim a campaign so concurrent scheduler/manual sends cannot double-dispatch."""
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
              AND status IN ('draft', 'scheduled', 'paused')
              AND claim_token IS NULL
            """,
            (claim_token, campaign_id, hospital_id),
        )
        claimed = cur.rowcount == 1

    if not claimed:
        current = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
        raise APIError(
            f"Campaign cannot be dispatched right now (current status: '{current['status']}').",
            409,
        )
    return claim_token


def dispatch_campaign(hospital_id, campaign_id):
    """Execute sending for all pending recipients of a campaign strictly within hospital_id."""
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    if campaign["template_approval_status"] != "APPROVED":
        raise APIError(
            f"Cannot dispatch campaign: template '{campaign['template_name']}' is "
            f"'{campaign['template_approval_status']}', not 'APPROVED'.",
            400,
        )

    claim_token = _claim_campaign_for_dispatch(hospital_id, campaign_id)
    rate_delay = float(
        current_app.config.get("CAMPAIGN_DISPATCH_RATE_DELAY_SECONDS", Config.CAMPAIGN_DISPATCH_RATE_DELAY_SECONDS)
        if has_app_context()
        else Config.CAMPAIGN_DISPATCH_RATE_DELAY_SECONDS
    )

    try:
        with db_cursor() as cur:
            cur.execute(
                """
                SELECT cr.id, cr.patient_id, cr.phone_number, cr.rendered_variables_json,
                       p.consent_status, p.deleted_at
                FROM campaign_recipients cr
                JOIN patients p ON cr.patient_id = p.id
                WHERE cr.campaign_id = %s AND cr.delivery_status = 'pending'
                ORDER BY cr.id ASC
                """,
                (campaign_id,),
            )
            pending_recipients = cur.fetchall()

        for idx, recipient in enumerate(pending_recipients):
            if recipient["deleted_at"] is not None or recipient["consent_status"] != "opted_in":
                reason = (
                    "Patient contact deleted before dispatch"
                    if recipient["deleted_at"] is not None
                    else "Patient opted out before dispatch"
                )
                with db_cursor(commit=True) as cur:
                    cur.execute(
                        """
                        UPDATE campaign_recipients
                        SET delivery_status = 'skipped_opt_out',
                            error_message = %s,
                            last_attempt_at = UTC_TIMESTAMP()
                        WHERE id = %s AND delivery_status = 'pending'
                        """,
                        (reason, recipient["id"]),
                    )
                continue

            header_params, body_params = _unpack_rendered_variables(recipient["rendered_variables_json"])
            send_result = send_template_message(
                to_phone=recipient["phone_number"],
                template_name=campaign["template_name"],
                language_code=campaign["template_language"],
                body_parameters=body_params,
                header_parameters=header_params,
            )
            attempts = int(send_result.get("attempts") or 1)

            with db_cursor(commit=True) as cur:
                if send_result["success"]:
                    cur.execute(
                        """
                        UPDATE campaign_recipients
                        SET delivery_status = 'sent',
                            whatsapp_message_id = %s,
                            sent_at = NOW(),
                            retry_count = retry_count + %s,
                            last_attempt_at = UTC_TIMESTAMP(),
                            error_code = NULL,
                            error_message = NULL
                        WHERE id = %s
                        """,
                        (send_result["message_id"], max(0, attempts - 1), recipient["id"]),
                    )
                    cur.execute(
                        """
                        INSERT INTO message_logs
                            (hospital_id, campaign_id, recipient_id, patient_id, whatsapp_message_id,
                             direction, event_type, status, payload_json)
                        VALUES (%s, %s, %s, %s, %s, 'outbound', 'send_attempt', 'sent', %s)
                        """,
                        (
                            hospital_id,
                            campaign_id,
                            recipient["id"],
                            recipient["patient_id"],
                            send_result["message_id"],
                            json.dumps(send_result.get("response") or send_result["payload"]),
                        ),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE campaign_recipients
                        SET delivery_status = 'failed',
                            error_code = %s,
                            error_message = %s,
                            retry_count = retry_count + %s,
                            last_attempt_at = UTC_TIMESTAMP()
                        WHERE id = %s
                        """,
                        (
                            send_result["error_code"],
                            (send_result["error_message"] or "")[:500],
                            max(0, attempts - 1),
                            recipient["id"],
                        ),
                    )
                    cur.execute(
                        """
                        INSERT INTO message_logs
                            (hospital_id, campaign_id, recipient_id, patient_id, whatsapp_message_id,
                             direction, event_type, status, payload_json)
                        VALUES (%s, %s, %s, %s, NULL, 'outbound', 'send_attempt', 'failed', %s)
                        """,
                        (
                            hospital_id,
                            campaign_id,
                            recipient["id"],
                            recipient["patient_id"],
                            json.dumps({
                                "error_code": send_result["error_code"],
                                "error_message": send_result["error_message"],
                                "attempts": attempts,
                            }),
                        ),
                    )

            if rate_delay > 0 and idx < len(pending_recipients) - 1:
                time.sleep(rate_delay)

        with db_cursor(commit=True) as cur:
            refresh_campaign_counters(cur, campaign_id)
            cur.execute(
                "SELECT sent_count, failed_count FROM campaigns WHERE id = %s",
                (campaign_id,),
            )
            totals = cur.fetchone() or {"sent_count": 0, "failed_count": 0}
            final_status = "failed" if (totals["sent_count"] == 0 and totals["failed_count"] > 0) else "completed"
            cur.execute(
                """
                UPDATE campaigns
                SET status = %s,
                    completed_at = NOW(),
                    claim_token = NULL,
                    claimed_at = NULL
                WHERE id = %s AND claim_token = %s
                """,
                (final_status, campaign_id, claim_token),
            )
    except Exception:
        logger.exception("Unexpected error dispatching campaign %s; releasing claim lock.", campaign_id)
        with db_cursor(commit=True) as cur:
            refresh_campaign_counters(cur, campaign_id)
            cur.execute(
                """
                UPDATE campaigns
                SET status = 'failed',
                    completed_at = NOW(),
                    claim_token = NULL,
                    claimed_at = NULL
                WHERE id = %s AND claim_token = %s
                """,
                (campaign_id, claim_token),
            )
        raise

    return get_campaign_by_id(hospital_id, campaign_id)


def dispatch_campaign_in_background(app, hospital_id, campaign_id):
    """Launch campaign dispatch on a background daemon thread (safe via atomic claim lock)."""
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    if campaign["template_approval_status"] != "APPROVED":
        raise APIError(
            f"Cannot dispatch campaign: template '{campaign['template_name']}' is "
            f"'{campaign['template_approval_status']}', not 'APPROVED'.",
            400,
        )
    if campaign["status"] not in {"draft", "scheduled", "paused"} or campaign.get("claim_token"):
        raise APIError(
            f"Campaign cannot be dispatched right now (current status: '{campaign['status']}').",
            409,
        )

    def _runner():
        with app.app_context():
            try:
                dispatch_campaign(hospital_id, campaign_id)
            except APIError as exc:
                logger.info("Background dispatch skipped for campaign %s: %s", campaign_id, exc.message)
            except Exception as exc:
                logger.exception("Background dispatch failed for campaign %s: %s", campaign_id, exc)

    thread = threading.Thread(target=_runner, name=f"campaign-dispatch-{campaign_id}", daemon=True)
    thread.start()
    return campaign


def cancel_campaign(hospital_id, campaign_id):
    """Cancel a draft, scheduled, or paused campaign strictly within hospital_id."""
    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE campaigns
            SET status = 'cancelled'
            WHERE id = %s
              AND hospital_id = %s
              AND status IN ('draft', 'scheduled', 'paused')
              AND claim_token IS NULL
            """,
            (campaign_id, hospital_id),
        )
        updated = cur.rowcount == 1
    if not updated:
        campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
        raise APIError(
            f"Only draft, scheduled, or paused campaigns can be cancelled (current: '{campaign['status']}').",
            400,
        )
    return get_campaign_by_id(hospital_id, campaign_id)


def delete_campaign(hospital_id, campaign_id):
    """Delete a draft or cancelled campaign strictly within hospital_id."""
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    if campaign["status"] not in {"draft", "cancelled"}:
        raise APIError("Only draft or cancelled campaigns can be deleted.", 409)
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM campaigns WHERE id = %s AND hospital_id = %s", (campaign_id, hospital_id))
