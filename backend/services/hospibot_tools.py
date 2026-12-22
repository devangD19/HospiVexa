"""RBAC-scoped, allowlisted live operational analytics tools for HospiBot.

NEVER executes arbitrary or LLM-generated SQL. Always derives hospital_id from
trusted server-side authentication context.
"""

from services.analytics_service import get_analytics_overview, get_platform_analytics
from services.whatsapp_service import get_hospital_whatsapp_status


def _wants_metric(q_lower, keywords):
    return any(kw in q_lower for kw in keywords)


def gather_live_context(query, admin, hospital_id):
    """Fetch strictly authorized live metrics matching the user's question.

    Returns (facts_list, citations_list).
    """
    q = (query or "").lower()
    role = admin.get("role")
    facts = []
    citations = []

    is_platform = role == "super_admin" and hospital_id is None
    wants_stats = _wants_metric(
        q,
        (
            "how many", "count", "total", "subscribed", "unsubscribed", "opted",
            "campaign", "performed", "best", "delivery", "delivered", "read",
            "fail", "failing", "failed", "stats", "metric", "performance",
            "month", "week", "today", "summary", "overview", "hospital",
        ),
    )
    wants_wa = _wants_metric(
        q,
        ("whatsapp", "connection", "connected", "token", "webhook", "waba", "health", "check my"),
    )

    days = 7 if ("week" in q or "7 day" in q) else (90 if ("quarter" in q or "90 day" in q) else 30)

    if is_platform:
        if wants_stats or wants_wa:
            pa = get_platform_analytics(days=days)
            pt = pa["platform_totals"]
            facts.append(
                f"Platform Totals (last {days} days): {pt['total_hospitals']} registered hospitals "
                f"({pt['active_hospitals']} active, {pt['suspended_hospitals']} suspended), "
                f"{pt['onboarding_completed_hospitals']} completed onboarding, "
                f"{pt['whatsapp_configured_hospitals']} WhatsApp configured "
                f"({pt['whatsapp_connected_hospitals']} connected). "
                f"Aggregate campaigns: {pt['total_campaigns']}; Accepted by Meta: {pt['total_sent']}; "
                f"Delivered (webhook-confirmed): {pt['total_delivered']}; Failed: {pt['total_failed']}; "
                f"Simulated (demo): {pt['total_simulated']}."
            )
            citations.append({
                "title": "Live Platform Aggregate Metrics",
                "category": "live_data",
                "scope": "platform",
                "score": 1.0,
            })
        return facts, citations

    # Hospital-scoped roles
    if wants_stats:
        ov = get_analytics_overview(hospital_id, days=days)
        t = ov["totals"]
        if role == "staff":
            # Hospital Staff receives ONLY permitted contact/subscription operational counts
            facts.append(
                f"Live Patient Contact Counts: {t['total_patients']} total active patients "
                f"({t['subscribed_patients']} subscribed to WhatsApp, {t['unsubscribed_patients']} unsubscribed)."
            )
            citations.append({
                "title": "Live Contact Subscription Counts",
                "category": "live_data",
                "scope": "hospital",
                "score": 1.0,
            })
        else:
            del_str = f"{t['delivery_rate']}%" if t["has_delivery_data"] else "unavailable (0 accepted)"
            read_str = f"{t['read_rate']}%" if t["has_read_data"] else "unavailable"
            fail_str = f"{t['failure_rate']}%" if t["has_failure_data"] else "unavailable"
            facts.append(
                f"Live Hospital Overview (last {days} days): {t['total_patients']} active patients "
                f"({t['subscribed_patients']} subscribed, {t['unsubscribed_patients']} unsubscribed). "
                f"Campaigns: {t['total_campaigns']} total ({t['active_campaigns']} active, "
                f"{t['scheduled_campaigns']} scheduled, {t['completed_campaigns']} completed, {t['failed_campaigns']} failed). "
                f"Messages: {t['total_sent']} accepted by Meta, {t['total_delivered']} delivered (webhook-confirmed), "
                f"{t['total_read']} read, {t['total_failed']} failed, {t['total_simulated']} simulated (demo). "
                f"Delivery rate: {del_str}; Read rate: {read_str}; Failure rate: {fail_str}."
            )
            # Highlight top-performing campaign if requested and real data exists
            camps = [c for c in ov.get("campaign_performance", []) if c.get("has_delivery_data")]
            if camps:
                best = max(camps, key=lambda c: (c["delivery_rate"], c["delivered_count"]))
                facts.append(
                    f"Best-performing campaign in range: '{best['name']}' "
                    f"({best['delivered_count']}/{best['sent_count']} delivered, {best['delivery_rate']}% delivery rate, "
                    f"{best['failed_count']} failed)."
                )
            elif t["total_campaigns"] > 0 and t["total_sent"] == 0:
                facts.append("No live Meta-accepted messages exist in this range yet, so a best-performing delivery rate cannot be determined.")

            citations.append({
                "title": "Live Hospital Analytics",
                "category": "live_data",
                "scope": "hospital",
                "score": 1.0,
            })

    if wants_wa and role == "admin":
        wa = get_hospital_whatsapp_status(hospital_id)
        mode_note = " (DEMO simulated mode active — live verification disabled)" if wa["simulated_mode"] else ""
        facts.append(
            f"WhatsApp Connection Health: status='{wa['connection_status']}', "
            f"configured={wa['configured']}, webhook_configured={wa['webhook_configured']}, "
            f"last_validated_at={wa['last_validated_at'] or 'never'}, "
            f"last_webhook_at={wa['last_webhook_at'] or 'never'}{mode_note}."
        )
        citations.append({
            "title": "Live WhatsApp Connection Status",
            "category": "live_data",
            "scope": "hospital",
            "score": 1.0,
        })

    return facts, citations
