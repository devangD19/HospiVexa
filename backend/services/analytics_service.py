import csv
import io
import re
from database.db import db_cursor
from services.campaign_service import get_campaign_by_id

_E164_PHONE_REGEX = re.compile(r"^\+[1-9]\d{7,14}$")
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value):
    """Neutralize spreadsheet formula injection in exported CSV cells."""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    if text[0] in _FORMULA_PREFIXES:
        # Preserve valid international E.164 phone numbers cleanly
        if text[0] == "+" and _E164_PHONE_REGEX.match(text):
            return text
        return f"'{text}"
    return text


def compute_rate(numerator, denominator):
    """Return rounded percentage rate safely clamped to 0..100."""
    if not denominator:
        return 0.0
    rate = (numerator / denominator) * 100.0
    return round(min(100.0, max(0.0, rate)), 2)


def get_analytics_overview(hospital_id):
    """Return hospital-scoped campaign, delivery, consent, and department analytics."""
    with db_cursor() as cur:
        cur.execute(
            """
            SELECT
                COUNT(*) AS total_campaigns,
                SUM(status = 'completed') AS completed_campaigns,
                COALESCE(SUM(total_recipients), 0) AS total_targeted,
                COALESCE(SUM(sent_count), 0) AS total_sent,
                COALESCE(SUM(delivered_count), 0) AS total_delivered,
                COALESCE(SUM(read_count), 0) AS total_read,
                COALESCE(SUM(failed_count), 0) AS total_failed
            FROM campaigns
            WHERE hospital_id = %s
            """,
            (hospital_id,),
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
        consent_breakdown = {row["consent_status"]: row["cnt"] for row in consent_rows}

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
            """
            SELECT id, name, status, total_recipients, sent_count, delivered_count,
                   read_count, failed_count, scheduled_at, completed_at, created_at
            FROM campaigns
            WHERE hospital_id = %s
            ORDER BY id DESC
            LIMIT 25
            """,
            (hospital_id,),
        )
        campaign_rows = []
        for row in cur.fetchall():
            sent = int(row["sent_count"] or 0)
            delivered = int(row["delivered_count"] or 0)
            read = int(row["read_count"] or 0)
            campaign_rows.append({
                **row,
                "delivery_rate": compute_rate(delivered, sent),
                "read_rate": compute_rate(read, max(delivered, read, sent)),
            })

    total_sent = int(c_totals.get("total_sent") or 0)
    total_delivered = int(c_totals.get("total_delivered") or 0)
    total_read = int(c_totals.get("total_read") or 0)

    return {
        "totals": {
            "total_campaigns": int(c_totals.get("total_campaigns") or 0),
            "completed_campaigns": int(c_totals.get("completed_campaigns") or 0),
            "total_targeted": int(c_totals.get("total_targeted") or 0),
            "total_sent": total_sent,
            "total_delivered": total_delivered,
            "total_read": total_read,
            "total_failed": int(c_totals.get("total_failed") or 0),
            "delivery_rate": compute_rate(total_delivered, total_sent),
            "read_rate": compute_rate(total_read, max(total_delivered, total_read, total_sent)),
        },
        "consent_breakdown": {
            "opted_in": int(consent_breakdown.get("opted_in", 0)),
            "opted_out": int(consent_breakdown.get("opted_out", 0)),
            "pending": int(consent_breakdown.get("pending", 0)),
        },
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

    return {
        "campaign": campaign,
        "status_breakdown": breakdown,
        "delivery_rate": compute_rate(delivered, sent),
        "read_rate": compute_rate(read, max(delivered, read, sent)),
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
