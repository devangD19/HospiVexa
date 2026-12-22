"""SQL-aggregated hospital and platform analytics plus sanitized audit log queries.

All queries run aggregations directly in MySQL (no loading whole tables into Python,
no N+1 loops). Platform Admin queries strictly return aggregated operational metrics
and NEVER expose patient names, phone numbers, message contents, or credentials.
"""

import csv
from datetime import date, datetime, timedelta, timezone
import io
import json

from database.db import db_cursor
from services.audit_service import _sanitize_details
from services.campaign_service import get_campaign_by_id
from services.errors import APIError
from services.validation import sanitize_csv_cell


_AUDIT_CATEGORIES = {
    "auth",
    "hospital",
    "patient",
    "template",
    "campaign",
    "whatsapp",
    "platform",
    "legal",
}


def compute_rate(numerator, denominator):
    """Return rounded percentage rate safely clamped to 0..100."""
    if not denominator:
        return 0.0
    rate = (numerator / denominator) * 100.0
    return round(min(100.0, max(0.0, rate)), 2)


def _parse_iso_date(raw_value, field_name):
    if not raw_value:
        return None
    text = str(raw_value).strip()
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise APIError(
            f"Invalid '{field_name}' date format. Use YYYY-MM-DD.",
            400,
        ) from exc


def parse_date_range(date_from=None, date_to=None, days=None, default_days=None):
    """Validate optional date_from, date_to, and days filters into (start_date, end_date, effective_days)."""
    parsed_from = _parse_iso_date(date_from, "date_from")
    parsed_to = _parse_iso_date(date_to, "date_to")

    if parsed_from or parsed_to:
        today_utc = datetime.now(timezone.utc).date()
        start = parsed_from or (parsed_to - timedelta(days=29))
        end = parsed_to or today_utc
        if start > end:
            raise APIError("'date_from' cannot be after 'date_to'.", 400)
        effective_days = (end - start).days + 1
        if effective_days > 366:
            raise APIError("Date range cannot exceed 366 days.", 400)
        return start, end, effective_days

    raw_days = days if days not in (None, "") else default_days
    if raw_days is None:
        return None, None, None
    try:
        n_days = int(raw_days)
    except (TypeError, ValueError) as exc:
        raise APIError("Query parameter 'days' must be an integer.", 400) from exc
    if n_days < 1 or n_days > 366:
        raise APIError("Query parameter 'days' must be between 1 and 366.", 400)

    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=n_days - 1)
    return start, end, n_days


def _audit_category_for_action(action):
    prefix = str(action or "").split(".", 1)[0].strip().lower()
    if prefix in _AUDIT_CATEGORIES:
        return prefix
    if prefix == "admin":
        return "auth"
    if prefix in {"segment", "consent"}:
        return "patient"
    return "other"


def _derive_wa_health_status(row):
    """Compute normalized WhatsApp connection status without exposing secrets."""
    has_phone = bool(row.get("phone_number_id"))
    has_token = bool(row.get("has_access_token"))
    is_active = bool(row.get("wa_is_active"))
    if not has_phone or not has_token or not is_active:
        return "not_configured"
    raw = (row.get("connection_status") or "").strip().lower()
    if raw in {"verification_required", "connected", "connection_failed", "token_invalid"}:
        return raw
    val = (row.get("last_validation_status") or "").strip().lower()
    if val == "valid":
        return "connected"
    if val == "token_invalid":
        return "token_invalid"
    if val in {"invalid", "network_error", "connection_failed"}:
        return "connection_failed"
    return "verification_required"


def get_analytics_overview(hospital_id, date_from=None, date_to=None, days=None):
    """Return hospital-scoped campaign, delivery trend, subscription, and department analytics."""
    start_date, end_date, effective_days = parse_date_range(date_from=date_from, date_to=date_to, days=days)

    camp_where = ["hospital_id = %s"]
    camp_params = [hospital_id]
    msg_where = ["hospital_id = %s"]
    msg_params = [hospital_id]
    if start_date and end_date:
        start_dt = f"{start_date.isoformat()} 00:00:00"
        end_dt = f"{end_date.isoformat()} 23:59:59"
        camp_where.append("created_at BETWEEN %s AND %s")
        camp_params.extend([start_dt, end_dt])
        msg_where.append("created_at BETWEEN %s AND %s")
        msg_params.extend([start_dt, end_dt])

    camp_where_sql = " AND ".join(camp_where)
    msg_where_sql = " AND ".join(msg_where)

    with db_cursor() as cur:
        cur.execute(
            f"""
            SELECT
                COUNT(*) AS total_campaigns,
                SUM(status = 'draft') AS draft_campaigns,
                SUM(status IN ('approved', 'running')) AS active_campaigns,
                SUM(status = 'scheduled') AS scheduled_campaigns,
                SUM(status = 'paused') AS paused_campaigns,
                SUM(status = 'completed') AS completed_campaigns,
                SUM(status = 'failed') AS failed_campaigns,
                SUM(status = 'cancelled') AS cancelled_campaigns,
                COALESCE(SUM(total_recipients), 0) AS total_targeted,
                COALESCE(SUM(sent_count), 0) AS total_sent,
                COALESCE(SUM(delivered_count), 0) AS total_delivered,
                COALESCE(SUM(read_count), 0) AS total_read,
                COALESCE(SUM(failed_count), 0) AS total_failed,
                COALESCE(SUM(uncertain_count), 0) AS total_uncertain,
                COALESCE(SUM(simulated_count), 0) AS total_simulated
            FROM campaigns
            WHERE {camp_where_sql}
            """,
            tuple(camp_params),
        )
        c_totals = cur.fetchone() or {}

        cur.execute(
            """
            SELECT consent_status, COUNT(*) AS cnt
            FROM patients
            WHERE hospital_id = %s AND deleted_at IS NULL
            GROUP BY consent_status
            """,
            (hospital_id,),
        )
        consent_rows = cur.fetchall()
        consent_breakdown = {row["consent_status"]: int(row["cnt"]) for row in consent_rows}

        cur.execute(
            f"""
            SELECT status, COUNT(*) AS cnt
            FROM campaigns
            WHERE {camp_where_sql}
            GROUP BY status
            """,
            tuple(camp_params),
        )
        status_map = {row["status"]: int(row["cnt"]) for row in cur.fetchall()}

        # Daily delivery trends from message_logs (strictly separates simulated from real deliveries)
        cur.execute(
            f"""
            SELECT
                DATE(created_at) AS day,
                SUM(direction = 'outbound' AND status = 'sent' AND is_simulated = FALSE) AS sent,
                SUM(direction = 'webhook_status' AND status = 'delivered') AS delivered,
                SUM(direction = 'webhook_status' AND status = 'read') AS read_cnt,
                SUM((direction IN ('outbound', 'webhook_status')) AND status = 'failed') AS failed,
                SUM(direction = 'outbound' AND is_simulated = TRUE) AS simulated
            FROM message_logs
            WHERE {msg_where_sql}
            GROUP BY DATE(created_at)
            ORDER BY day ASC
            LIMIT 366
            """,
            tuple(msg_params),
        )
        delivery_trends = [
            {
                "date": row["day"].isoformat() if hasattr(row["day"], "isoformat") else str(row["day"]),
                "sent": int(row["sent"] or 0),
                "delivered": int(row["delivered"] or 0),
                "read": int(row["read_cnt"] or 0),
                "failed": int(row["failed"] or 0),
                "simulated": int(row["simulated"] or 0),
            }
            for row in cur.fetchall()
        ]

        cur.execute(
            """
            SELECT
                COALESCE(NULLIF(department, ''), 'Unassigned') AS department,
                COUNT(*) AS patient_count,
                SUM(consent_status = 'opted_in') AS opted_in_count
            FROM patients
            WHERE hospital_id = %s AND deleted_at IS NULL
            GROUP BY COALESCE(NULLIF(department, ''), 'Unassigned')
            ORDER BY patient_count DESC
            LIMIT 15
            """,
            (hospital_id,),
        )
        department_breakdown = [
            {
                "department": row["department"],
                "patient_count": int(row["patient_count"]),
                "opted_in_count": int(row["opted_in_count"] or 0),
            }
            for row in cur.fetchall()
        ]

        cur.execute(
            f"""
            SELECT id, name, category, status, total_recipients, eligible_count, excluded_count,
                   sent_count, delivered_count, read_count, failed_count, uncertain_count,
                   simulated_count, scheduled_at, completed_at, created_at
            FROM campaigns
            WHERE {camp_where_sql}
            ORDER BY id DESC
            LIMIT 25
            """,
            tuple(camp_params),
        )
        campaign_rows = []
        for row in cur.fetchall():
            sent = int(row["sent_count"] or 0)
            delivered = int(row["delivered_count"] or 0)
            read = int(row["read_count"] or 0)
            failed = int(row["failed_count"] or 0)
            campaign_rows.append({
                **row,
                "delivery_rate": compute_rate(delivered, sent),
                "read_rate": compute_rate(read, max(delivered, read, sent)),
                "failure_rate": compute_rate(failed, sent + failed),
                "has_delivery_data": sent > 0,
            })

    total_sent = int(c_totals.get("total_sent") or 0)
    total_delivered = int(c_totals.get("total_delivered") or 0)
    total_read = int(c_totals.get("total_read") or 0)
    total_failed = int(c_totals.get("total_failed") or 0)
    opted_in = consent_breakdown.get("opted_in", 0)
    opted_out = consent_breakdown.get("opted_out", 0)
    pending = consent_breakdown.get("pending", 0)
    total_patients = opted_in + opted_out + pending

    status_keys = ["draft", "approved", "scheduled", "running", "paused", "completed", "failed", "cancelled"]
    campaign_status_distribution = [
        {"status": key, "count": status_map.get(key, 0)} for key in status_keys
    ]

    return {
        "date_range": {
            "date_from": start_date.isoformat() if start_date else None,
            "date_to": end_date.isoformat() if end_date else None,
            "days": effective_days,
        },
        "totals": {
            "total_patients": total_patients,
            "subscribed_patients": opted_in,
            "unsubscribed_patients": opted_out + pending,
            "pending_patients": pending,
            "total_campaigns": int(c_totals.get("total_campaigns") or 0),
            "draft_campaigns": int(c_totals.get("draft_campaigns") or 0),
            "active_campaigns": int(c_totals.get("active_campaigns") or 0),
            "scheduled_campaigns": int(c_totals.get("scheduled_campaigns") or 0),
            "paused_campaigns": int(c_totals.get("paused_campaigns") or 0),
            "completed_campaigns": int(c_totals.get("completed_campaigns") or 0),
            "failed_campaigns": int(c_totals.get("failed_campaigns") or 0),
            "cancelled_campaigns": int(c_totals.get("cancelled_campaigns") or 0),
            "total_targeted": int(c_totals.get("total_targeted") or 0),
            "total_sent": total_sent,
            "total_delivered": total_delivered,
            "total_read": total_read,
            "total_failed": total_failed,
            "total_uncertain": int(c_totals.get("total_uncertain") or 0),
            "total_simulated": int(c_totals.get("total_simulated") or 0),
            "delivery_rate": compute_rate(total_delivered, total_sent),
            "read_rate": compute_rate(total_read, max(total_delivered, total_read, total_sent)),
            "failure_rate": compute_rate(total_failed, total_sent + total_failed),
            "has_delivery_data": total_sent > 0,
            "has_read_data": max(total_delivered, total_read, total_sent) > 0,
            "has_failure_data": (total_sent + total_failed) > 0,
        },
        "consent_breakdown": {
            "opted_in": opted_in,
            "opted_out": opted_out,
            "pending": pending,
        },
        "subscription_distribution": {
            "subscribed": opted_in,
            "unsubscribed": opted_out + pending,
            "total": total_patients,
        },
        "campaign_status_distribution": campaign_status_distribution,
        "delivery_trends": delivery_trends,
        "department_breakdown": department_breakdown,
        "campaign_performance": campaign_rows,
    }


def get_campaign_analytics(hospital_id, campaign_id):
    """Return recipient delivery status breakdown for one campaign strictly within hospital_id."""
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=False)
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT delivery_status, COUNT(*) AS cnt
            FROM campaign_recipients
            WHERE campaign_id = %s
            GROUP BY delivery_status
            """,
            (campaign_id,),
        )
        breakdown = {row["delivery_status"]: int(row["cnt"]) for row in cur.fetchall()}

    delivered = int(campaign["delivered_count"] or 0)
    read = int(campaign["read_count"] or 0)
    sent = int(campaign["sent_count"] or 0)
    failed = int(campaign["failed_count"] or 0)

    return {
        "campaign": campaign,
        "status_breakdown": breakdown,
        "delivery_rate": compute_rate(delivered, sent),
        "read_rate": compute_rate(read, max(delivered, read, sent)),
        "failure_rate": compute_rate(failed, sent + failed),
        "has_delivery_data": sent > 0,
    }


def get_platform_analytics(date_from=None, date_to=None, days=None, search=None, status=None):
    """Return strictly aggregated Platform Admin analytics (ZERO patient PII, messages, or secrets)."""
    start_date, end_date, effective_days = parse_date_range(date_from=date_from, date_to=date_to, days=days)

    camp_join_filter = ""
    camp_join_params = []
    trend_where = []
    trend_params = []
    reg_where = []
    reg_params = []
    if start_date and end_date:
        start_dt = f"{start_date.isoformat()} 00:00:00"
        end_dt = f"{end_date.isoformat()} 23:59:59"
        camp_join_filter = "AND created_at BETWEEN %s AND %s"
        camp_join_params = [start_dt, end_dt]
        trend_where.append("created_at BETWEEN %s AND %s")
        trend_params.extend([start_dt, end_dt])
        reg_where.append("created_at BETWEEN %s AND %s")
        reg_params.extend([start_dt, end_dt])

    hosp_where = []
    hosp_params = []
    if status and status.strip():
        hosp_where.append("h.verification_status = %s")
        hosp_params.append(status.strip().lower())
    if search and search.strip():
        hosp_where.append("h.official_name LIKE %s")
        hosp_params.append(f"%{search.strip()}%")
    hosp_where_sql = f"WHERE {' AND '.join(hosp_where)}" if hosp_where else ""

    with db_cursor() as cur:
        # Single aggregate query per hospital (zero N+1 queries, zero patient PII)
        cur.execute(
            f"""
            SELECT
                h.id AS hospital_id,
                h.official_name,
                h.verification_status,
                h.is_active,
                h.onboarding_completed_at,
                COALESCE(p_agg.patient_count, 0) AS total_patients,
                COALESCE(c_agg.total_campaigns, 0) AS total_campaigns,
                COALESCE(c_agg.active_campaigns, 0) AS active_campaigns,
                COALESCE(c_agg.total_sent, 0) AS total_sent,
                COALESCE(c_agg.total_delivered, 0) AS total_delivered,
                COALESCE(c_agg.total_failed, 0) AS total_failed,
                COALESCE(c_agg.total_simulated, 0) AS total_simulated,
                wa.phone_number_id,
                (wa.access_token_encrypted IS NOT NULL AND wa.access_token_encrypted != '') AS has_access_token,
                wa.is_active AS wa_is_active,
                wa.connection_status,
                wa.last_validation_status
            FROM hospitals h
            LEFT JOIN (
                SELECT hospital_id, COUNT(*) AS patient_count
                FROM patients
                WHERE deleted_at IS NULL
                GROUP BY hospital_id
            ) p_agg ON p_agg.hospital_id = h.id
            LEFT JOIN (
                SELECT hospital_id,
                       COUNT(*) AS total_campaigns,
                       SUM(status IN ('approved', 'running')) AS active_campaigns,
                       COALESCE(SUM(sent_count), 0) AS total_sent,
                       COALESCE(SUM(delivered_count), 0) AS total_delivered,
                       COALESCE(SUM(failed_count), 0) AS total_failed,
                       COALESCE(SUM(simulated_count), 0) AS total_simulated
                FROM campaigns
                WHERE 1=1 {camp_join_filter}
                GROUP BY hospital_id
            ) c_agg ON c_agg.hospital_id = h.id
            LEFT JOIN hospital_whatsapp_configs wa ON wa.hospital_id = h.id
            {hosp_where_sql}
            ORDER BY h.official_name ASC
            """,
            tuple(camp_join_params + hosp_params),
        )
        rows = cur.fetchall()

        # Hospital registration trends
        reg_sql = f"WHERE {' AND '.join(reg_where)}" if reg_where else ""
        cur.execute(
            f"""
            SELECT DATE(created_at) AS day, COUNT(*) AS cnt
            FROM hospitals
            {reg_sql}
            GROUP BY DATE(created_at)
            ORDER BY day ASC
            LIMIT 366
            """,
            tuple(reg_params),
        )
        registration_trends = [
            {"date": r["day"].isoformat() if hasattr(r["day"], "isoformat") else str(r["day"]), "count": int(r["cnt"])}
            for r in cur.fetchall()
        ]

        # Platform-wide daily message delivery trends (aggregate only)
        tr_sql = f"WHERE {' AND '.join(trend_where)}" if trend_where else ""
        cur.execute(
            f"""
            SELECT
                DATE(created_at) AS day,
                SUM(direction = 'outbound' AND status = 'sent' AND is_simulated = FALSE) AS sent,
                SUM(direction = 'webhook_status' AND status = 'delivered') AS delivered,
                SUM(direction = 'webhook_status' AND status = 'read') AS read_cnt,
                SUM((direction IN ('outbound', 'webhook_status')) AND status = 'failed') AS failed,
                SUM(direction = 'outbound' AND is_simulated = TRUE) AS simulated
            FROM message_logs
            {tr_sql}
            GROUP BY DATE(created_at)
            ORDER BY day ASC
            LIMIT 366
            """,
            tuple(trend_params),
        )
        delivery_trends = [
            {
                "date": r["day"].isoformat() if hasattr(r["day"], "isoformat") else str(r["day"]),
                "sent": int(r["sent"] or 0),
                "delivered": int(r["delivered"] or 0),
                "read": int(r["read_cnt"] or 0),
                "failed": int(r["failed"] or 0),
                "simulated": int(r["simulated"] or 0),
            }
            for r in cur.fetchall()
        ]

        # Platform campaign status distribution
        c_tr_sql = f"WHERE {' AND '.join(trend_where)}" if trend_where else ""
        cur.execute(
            f"""
            SELECT status, COUNT(*) AS cnt
            FROM campaigns
            {c_tr_sql}
            GROUP BY status
            """,
            tuple(trend_params),
        )
        c_status_map = {r["status"]: int(r["cnt"]) for r in cur.fetchall()}

    wa_counts = {
        "not_configured": 0,
        "verification_required": 0,
        "connected": 0,
        "connection_failed": 0,
        "token_invalid": 0,
    }
    hospital_usage = []
    active_hospitals = 0
    suspended_hospitals = 0
    onboarding_completed = 0
    wa_configured = 0
    wa_connected = 0
    total_campaigns = 0
    total_sent = 0
    total_delivered = 0
    total_failed = 0
    total_simulated = 0

    for row in rows:
        wa_status = _derive_wa_health_status(row)
        wa_counts[wa_status] = wa_counts.get(wa_status, 0) + 1
        is_configured = wa_status != "not_configured"
        if is_configured:
            wa_configured += 1
        if wa_status == "connected":
            wa_connected += 1
        if row["verification_status"] in {"active", "verified"} and row["is_active"]:
            active_hospitals += 1
        elif row["verification_status"] == "suspended":
            suspended_hospitals += 1
        if row["onboarding_completed_at"] is not None:
            onboarding_completed += 1

        c_cnt = int(row["total_campaigns"] or 0)
        s_cnt = int(row["total_sent"] or 0)
        d_cnt = int(row["total_delivered"] or 0)
        f_cnt = int(row["total_failed"] or 0)
        sim_cnt = int(row["total_simulated"] or 0)
        total_campaigns += c_cnt
        total_sent += s_cnt
        total_delivered += d_cnt
        total_failed += f_cnt
        total_simulated += sim_cnt

        hospital_usage.append({
            "hospital_id": row["hospital_id"],
            "official_name": row["official_name"],
            "verification_status": row["verification_status"],
            "onboarding_completed": row["onboarding_completed_at"] is not None,
            "total_patients": int(row["total_patients"] or 0),
            "total_campaigns": c_cnt,
            "active_campaigns": int(row["active_campaigns"] or 0),
            "total_sent": s_cnt,
            "total_delivered": d_cnt,
            "total_failed": f_cnt,
            "total_simulated": sim_cnt,
            "whatsapp_configured": is_configured,
            "connection_status": wa_status,
        })

    return {
        "date_range": {
            "date_from": start_date.isoformat() if start_date else None,
            "date_to": end_date.isoformat() if end_date else None,
            "days": effective_days,
        },
        "platform_totals": {
            "total_hospitals": len(rows),
            "active_hospitals": active_hospitals,
            "suspended_hospitals": suspended_hospitals,
            "onboarding_completed_hospitals": onboarding_completed,
            "whatsapp_configured_hospitals": wa_configured,
            "whatsapp_connected_hospitals": wa_connected,
            "total_campaigns": total_campaigns,
            "total_sent": total_sent,
            "total_delivered": total_delivered,
            "total_failed": total_failed,
            "total_simulated": total_simulated,
        },
        "hospital_usage": hospital_usage,
        "registration_trends": registration_trends,
        "delivery_trends": delivery_trends,
        "whatsapp_health_distribution": [
            {"status": k, "count": v} for k, v in wa_counts.items()
        ],
        "campaign_status_distribution": [
            {"status": k, "count": c_status_map.get(k, 0)}
            for k in ("draft", "approved", "scheduled", "running", "paused", "completed", "failed", "cancelled")
        ],
    }


def list_platform_audit_logs(
    search=None,
    category=None,
    date_from=None,
    date_to=None,
    page=1,
    limit=25,
    offset=0,
):
    """Return paginated, re-sanitized audit logs for Platform Admin monitoring."""
    start_date, end_date, _ = parse_date_range(date_from=date_from, date_to=date_to)
    where = []
    params = []

    if search and search.strip():
        term = f"%{search.strip()}%"
        where.append("(l.action LIKE %s OR COALESCE(a.full_name, '') LIKE %s OR COALESCE(h.official_name, '') LIKE %s)")
        params.extend([term, term, term])
    if category and category.strip():
        cat = category.strip().lower()
        if cat == "auth":
            where.append("(l.action LIKE 'auth.%' OR l.action LIKE 'admin.%')")
        elif cat == "patient":
            where.append("(l.action LIKE 'patient.%' OR l.action LIKE 'segment.%' OR l.action LIKE 'consent.%')")
        elif cat in _AUDIT_CATEGORIES:
            where.append("l.action LIKE %s")
            params.append(f"{cat}.%")
        elif cat == "other":
            for prefix in _AUDIT_CATEGORIES | {"admin", "segment", "consent"}:
                where.append("l.action NOT LIKE %s")
                params.append(f"{prefix}.%")
    if start_date and end_date:
        where.append("l.created_at BETWEEN %s AND %s")
        params.extend([f"{start_date.isoformat()} 00:00:00", f"{end_date.isoformat()} 23:59:59"])

    where_sql = f"WHERE {' AND '.join(where)}" if where else ""

    with db_cursor() as cur:
        cur.execute(
            f"""
            SELECT COUNT(*) AS total
            FROM admin_audit_logs l
            LEFT JOIN admins a ON l.admin_id = a.id
            LEFT JOIN hospitals h ON l.hospital_id = h.id
            {where_sql}
            """,
            tuple(params),
        )
        total = int((cur.fetchone() or {}).get("total") or 0)

        cur.execute(
            f"""
            SELECT l.id, l.action, l.resource_type, l.resource_id, l.details_json,
                   l.ip_address, l.created_at,
                   a.full_name AS actor_name, a.role AS actor_role,
                   h.official_name AS hospital_name, l.hospital_id
            FROM admin_audit_logs l
            LEFT JOIN admins a ON l.admin_id = a.id
            LEFT JOIN hospitals h ON l.hospital_id = h.id
            {where_sql}
            ORDER BY l.id DESC
            LIMIT %s OFFSET %s
            """,
            tuple(params + [limit, offset]),
        )
        raw_logs = cur.fetchall()

    logs = []
    for row in raw_logs:
        details = None
        if row["details_json"]:
            try:
                parsed = json.loads(row["details_json"]) if isinstance(row["details_json"], str) else row["details_json"]
                details = _sanitize_details(parsed)
            except Exception:
                details = None
        logs.append({
            "id": row["id"],
            "action": row["action"],
            "category": _audit_category_for_action(row["action"]),
            "actor_name": row["actor_name"] or "System",
            "actor_role": row["actor_role"] or "system",
            "hospital_id": row["hospital_id"],
            "hospital_name": row["hospital_name"],
            "resource_type": row["resource_type"],
            "resource_id": row["resource_id"],
            "details": details,
            "created_at": row["created_at"],
        })

    return {
        "logs": logs,
        "pagination": {
            "page": page,
            "limit": limit,
            "total": total,
            "total_pages": max(1, (total + limit - 1) // limit),
        },
    }


def export_campaign_report_csv(hospital_id, campaign_id):
    """Generate a formula-safe CSV delivery report for a campaign strictly within hospital_id."""
    campaign = get_campaign_by_id(hospital_id, campaign_id, include_recipients=True)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "campaign_id",
        "campaign_name",
        "patient_name",
        "phone_number",
        "department",
        "consent_status",
        "delivery_status",
        "whatsapp_message_id",
        "error_code",
        "error_message",
        "sent_at",
        "delivered_at",
        "read_at",
    ])
    for rec in campaign.get("recipients", []):
        writer.writerow([
            sanitize_csv_cell(campaign["id"]),
            sanitize_csv_cell(campaign["name"]),
            sanitize_csv_cell(rec.get("patient_name")),
            sanitize_csv_cell(rec.get("phone_number")),
            sanitize_csv_cell(rec.get("department") or ""),
            sanitize_csv_cell(rec.get("consent_status")),
            sanitize_csv_cell(rec.get("delivery_status")),
            sanitize_csv_cell(rec.get("whatsapp_message_id") or ""),
            sanitize_csv_cell(rec.get("error_code") or ""),
            sanitize_csv_cell(rec.get("error_message") or ""),
            sanitize_csv_cell(rec.get("sent_at") or ""),
            sanitize_csv_cell(rec.get("delivered_at") or ""),
            sanitize_csv_cell(rec.get("read_at") or ""),
        ])
    return output.getvalue()
