from datetime import datetime
import json
from database.db import db_cursor
from services.errors import APIError
from services.template_service import get_template_by_id
from services.whatsapp_service import send_template_message


def parse_scheduled_datetime(value):
    """Parse an ISO-8601 datetime string into naive UTC/local MySQL DATETIME."""
    if not value:
        return None
    clean = str(value).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(clean)
        return dt.replace(tzinfo=None)
    except ValueError as exc:
        raise APIError(
            "Invalid scheduled_at datetime format. Use ISO format such as 2026-12-20T10:30:00.",
            400,
        ) from exc


def resolve_patient_variables(patient, template_variables, variable_count):
    """Build ordered list of template parameter strings for a specific patient."""
    if variable_count <= 0:
        return []

    mapping = template_variables if isinstance(template_variables, dict) else {}
    field_lookup = {
        "{{patient.full_name}}": patient.get("full_name") or "",
        "{{patient.department}}": patient.get("department") or "General",
        "{{patient.patient_code}}": patient.get("patient_code") or "",
        "{{patient.phone_number}}": patient.get("phone_number") or "",
    }

    resolved = []
    for idx in range(1, variable_count + 1):
        raw_val = str(mapping.get(str(idx), "")).strip()
        if raw_val in field_lookup:
            resolved.append(field_lookup[raw_val] or "Patient")
        else:
            resolved.append(raw_val or patient.get("full_name") or "Patient")
    return resolved


def select_audience(patient_ids=None, target_department=None, target_tag=None):
    """Select target patient contacts while enforcing consent rules."""
    with db_cursor() as cur:
        if patient_ids:
            if not isinstance(patient_ids, list) or not all(isinstance(x, int) for x in patient_ids):
                raise APIError("patient_ids must be a list of integer IDs.", 400)
            placeholders = ", ".join(["%s"] * len(patient_ids))
            cur.execute(
                f"""
                SELECT id, patient_code, full_name, phone_number, department, consent_status
                FROM patients
                WHERE id IN ({placeholders})
                """,
                tuple(patient_ids),
            )
            return cur.fetchall()

        where_clauses = ["consent_status = 'opted_in'"]
        params = []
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


def create_campaign(data, admin_id):
    """Create a campaign, resolve recipients, and store snapshot records."""
    name = data["name"].strip()
    description = (data.get("description") or "").strip() or None
    template_id = data.get("template_id")
    if not isinstance(template_id, int):
        try:
            template_id = int(template_id)
        except (TypeError, ValueError) as exc:
            raise APIError("template_id must be a valid integer.", 400) from exc

    template = get_template_by_id(template_id)
    scheduled_at = parse_scheduled_datetime(data.get("scheduled_at"))
    status = "scheduled" if scheduled_at else "draft"

    target_department = (data.get("target_department") or "").strip() or None
    target_tag = (data.get("target_tag") or "").strip() or None
    template_variables = data.get("template_variables") or {}
    patient_ids = data.get("patient_ids")

    audience = select_audience(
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

    with db_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO campaigns
                (name, description, template_id, target_department, target_tag,
                 template_variables_json, status, scheduled_at, total_recipients, created_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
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
            )
            cur.execute(
                """
                INSERT INTO campaign_recipients
                    (campaign_id, patient_id, phone_number, rendered_variables_json, delivery_status)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    campaign_id,
                    patient["id"],
                    patient["phone_number"],
                    json.dumps(rendered_vars),
                    delivery_status,
                ),
            )

    return get_campaign_by_id(campaign_id)


def list_campaigns(status=None, search=None, page=1, limit=25, offset=0):
    """List campaigns with template details and pagination."""
    where_clauses = []
    params = []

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


def get_campaign_by_id(campaign_id, include_recipients=True):
    """Fetch a campaign and its recipients."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT c.*, t.name AS template_name, t.category AS template_category,
                   t.language_code AS template_language, t.body_text AS template_body,
                   t.header_text AS template_header, t.footer_text AS template_footer,
                   t.approval_status AS template_approval_status
            FROM campaigns c
            JOIN whatsapp_templates t ON c.template_id = t.id
            WHERE c.id = %s
            """,
            (campaign_id,),
        )
        campaign = cur.fetchone()
        if not campaign:
            raise APIError("Campaign not found.", 404)

        if include_recipients:
            cur.execute(
                """
                SELECT cr.*, p.full_name AS patient_name, p.department, p.consent_status
                FROM campaign_recipients cr
                JOIN patients p ON cr.patient_id = p.id
                WHERE cr.campaign_id = %s
                ORDER BY cr.id ASC
                """,
                (campaign_id,),
            )
            campaign["recipients"] = cur.fetchall()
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


def dispatch_campaign(campaign_id):
    """Execute sending for all pending recipients of a campaign."""
    campaign = get_campaign_by_id(campaign_id, include_recipients=False)
    if campaign["status"] in {"cancelled", "completed"}:
        raise APIError(f"Campaign with status '{campaign['status']}' cannot be dispatched.", 400)

    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE campaigns SET status = 'running', started_at = COALESCE(started_at, NOW()) WHERE id = %s",
            (campaign_id,),
        )

    with db_cursor() as cur:
        cur.execute(
            """
            SELECT cr.id, cr.patient_id, cr.phone_number, cr.rendered_variables_json,
                   p.consent_status
            FROM campaign_recipients cr
            JOIN patients p ON cr.patient_id = p.id
            WHERE cr.campaign_id = %s AND cr.delivery_status = 'pending'
            ORDER BY cr.id ASC
            """,
            (campaign_id,),
        )
        pending_recipients = cur.fetchall()

    for recipient in pending_recipients:
        if recipient["consent_status"] != "opted_in":
            with db_cursor(commit=True) as cur:
                cur.execute(
                    """
                    UPDATE campaign_recipients
                    SET delivery_status = 'skipped_opt_out',
                        error_message = 'Patient opted out before dispatch'
                    WHERE id = %s
                    """,
                    (recipient["id"],),
                )
            continue

        raw_vars = recipient["rendered_variables_json"]
        if isinstance(raw_vars, str):
            body_params = json.loads(raw_vars)
        elif isinstance(raw_vars, list):
            body_params = raw_vars
        else:
            body_params = []

        send_result = send_template_message(
            to_phone=recipient["phone_number"],
            template_name=campaign["template_name"],
            language_code=campaign["template_language"],
            body_parameters=body_params,
        )

        with db_cursor(commit=True) as cur:
            if send_result["success"]:
                cur.execute(
                    """
                    UPDATE campaign_recipients
                    SET delivery_status = 'sent',
                        whatsapp_message_id = %s,
                        sent_at = NOW(),
                        error_code = NULL,
                        error_message = NULL
                    WHERE id = %s
                    """,
                    (send_result["message_id"], recipient["id"]),
                )
                cur.execute(
                    """
                    INSERT INTO message_logs
                        (campaign_id, recipient_id, patient_id, whatsapp_message_id,
                         direction, event_type, status, payload_json)
                    VALUES (%s, %s, %s, %s, 'outbound', 'send_attempt', 'sent', %s)
                    """,
                    (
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
                        error_message = %s
                    WHERE id = %s
                    """,
                    (
                        send_result["error_code"],
                        (send_result["error_message"] or "")[:500],
                        recipient["id"],
                    ),
                )
                cur.execute(
                    """
                    INSERT INTO message_logs
                        (campaign_id, recipient_id, patient_id, whatsapp_message_id,
                         direction, event_type, status, payload_json)
                    VALUES (%s, %s, %s, NULL, 'outbound', 'send_attempt', 'failed', %s)
                    """,
                    (
                        campaign_id,
                        recipient["id"],
                        recipient["patient_id"],
                        json.dumps({
                            "error_code": send_result["error_code"],
                            "error_message": send_result["error_message"],
                        }),
                    ),
                )

    with db_cursor(commit=True) as cur:
        refresh_campaign_counters(cur, campaign_id)
        cur.execute(
            "SELECT sent_count, failed_count FROM campaigns WHERE id = %s",
            (campaign_id,),
        )
        totals = cur.fetchone()
        final_status = "failed" if (totals["sent_count"] == 0 and totals["failed_count"] > 0) else "completed"
        cur.execute(
            "UPDATE campaigns SET status = %s, completed_at = NOW() WHERE id = %s",
            (final_status, campaign_id),
        )

    return get_campaign_by_id(campaign_id)


def cancel_campaign(campaign_id):
    """Cancel a draft or scheduled campaign."""
    campaign = get_campaign_by_id(campaign_id, include_recipients=False)
    if campaign["status"] not in {"draft", "scheduled", "paused"}:
        raise APIError(
            f"Only draft, scheduled, or paused campaigns can be cancelled (current: '{campaign['status']}').",
            400,
        )
    with db_cursor(commit=True) as cur:
        cur.execute("UPDATE campaigns SET status = 'cancelled' WHERE id = %s", (campaign_id,))
    return get_campaign_by_id(campaign_id)


def delete_campaign(campaign_id):
    """Delete a draft or cancelled campaign."""
    campaign = get_campaign_by_id(campaign_id, include_recipients=False)
    if campaign["status"] not in {"draft", "cancelled"}:
        raise APIError("Only draft or cancelled campaigns can be deleted.", 409)
    with db_cursor(commit=True) as cur:
        cur.execute("DELETE FROM campaigns WHERE id = %s", (campaign_id,))
