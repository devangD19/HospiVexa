"""Phase 8 tests: hospital & platform analytics aggregations, date-range filters,
zero-denominator honesty, simulated exclusion, Platform Admin privacy separation,
audit log filtering/pagination/redaction, RBAC, and cross-hospital isolation."""

from datetime import datetime, timedelta, timezone
import json
import os
import unittest

from config.settings import Config
from database.db import db_cursor, reset_pools
from database.setup_test_db import TEST_DB_NAME, ensure_test_database

if TEST_DB_NAME == os.getenv("DB_NAME", "hospital_campaign"):
    raise RuntimeError("Refusing to run test suite against live database!")

Config.DB_NAME = TEST_DB_NAME
reset_pools()

from app import create_app
from services.rate_limiter import limiter


class Phase8AnalyticsTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_test_database()
        cls.app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "SECRET_KEY": "phase8-test-secret-key-at-least-32-chars",
                "CREDENTIALS_ENCRYPTION_KEY": "phase8-test-fernet-passphrase-for-suite",
                "ALLOW_UNSIGNED_WEBHOOKS": False,
                "SIMULATED_WHATSAPP_DISPATCH": False,
            },
        )
        cls.client = cls.app.test_client()

    def setUp(self):
        limiter.reset()
        self._truncate_all()

        plat = self.client.post(
            "/api/auth/register",
            json={"full_name": "Platform Admin", "email": "plat@p8.local", "password": "StrongPassword123!"},
        )
        self.platform_headers = {"Authorization": f"Bearer {plat.get_json()['access_token']}"}
        self.hid_a, self.headers_a = self._register_hospital("Summit Medical", "a@p8.local", "9840001001")
        self.hid_b, self.headers_b = self._register_hospital("Valley Clinic", "b@p8.local", "9840001002")

        st = self.client.post(
            "/api/auth/register",
            headers=self.headers_a,
            json={"full_name": "Staff A", "email": "staff@p8.local", "password": "StrongPassword123!", "role": "staff"},
        )
        self.headers_staff = {"Authorization": f"Bearer {st.get_json()['access_token']}"}

    def _truncate_all(self):
        with db_cursor(commit=True) as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS = 0")
            for table in (
                "campaign_events",
                "webhook_events",
                "dispatch_jobs",
                "admin_audit_logs",
                "revoked_tokens",
                "email_verification_tokens",
                "password_reset_tokens",
                "password_reset_otps",
                "legal_acceptances",
                "hospital_verifications",
                "hospital_documents",
                "hospital_profiles",
                "hospital_whatsapp_configs",
                "consent_audit_logs",
                "message_logs",
                "campaign_recipients",
                "campaigns",
                "patient_segments",
                "patient_tags",
                "whatsapp_templates",
                "patients",
                "admins",
                "hospitals",
            ):
                cur.execute(f"TRUNCATE TABLE `{table}`")
            cur.execute("SET FOREIGN_KEY_CHECKS = 1")

    def _register_hospital(self, name, email, phone):
        reg = self.client.post(
            "/api/hospitals/register",
            json={
                "hospital_name": name,
                "full_name": f"Admin {name}",
                "email": email,
                "mobile_number": phone,
                "password": "Strong@Password1!",
                "confirm_password": "Strong@Password1!",
                "accepted_terms": True,
                "accepted_privacy": True,
            },
        )
        hid = reg.get_json()["hospital"]["id"]
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE admins SET email_verified = TRUE WHERE email = %s", (email,))
        return hid, {"Authorization": f"Bearer {reg.get_json()['access_token']}"}

    def test_empty_database_and_zero_denominator_honesty(self):
        ov = self.client.get("/api/analytics/overview?days=30", headers=self.headers_a)
        self.assertEqual(ov.status_code, 200)
        data = ov.get_json()
        self.assertEqual(data["totals"]["total_patients"], 0)
        self.assertEqual(data["totals"]["total_campaigns"], 0)
        self.assertFalse(data["totals"]["has_delivery_data"])
        self.assertFalse(data["totals"]["has_read_data"])
        self.assertFalse(data["totals"]["has_failure_data"])
        self.assertEqual(data["delivery_trends"], [])

        # Invalid date filters rejected with 400
        self.assertEqual(self.client.get("/api/analytics/overview?date_from=not-a-date", headers=self.headers_a).status_code, 400)
        self.assertEqual(
            self.client.get("/api/analytics/overview?date_from=2026-12-20&date_to=2026-12-01", headers=self.headers_a).status_code,
            400,
        )
        self.assertEqual(self.client.get("/api/analytics/overview?days=999", headers=self.headers_a).status_code, 400)

    def test_hospital_kpi_date_range_simulated_separation_and_tenant_isolation(self):
        # Seed patients for Hospital A (2 subscribed, 1 unsubscribed) and Hospital B (1 subscribed)
        pa1 = self.client.post("/api/patients", headers=self.headers_a, json={"full_name": "Secret Alice", "phone_number": "9841000001", "department": "Cardiology", "consent_status": "opted_in"}).get_json()["patient"]
        pa2 = self.client.post("/api/patients", headers=self.headers_a, json={"full_name": "Secret Bob", "phone_number": "9841000002", "department": "Cardiology", "consent_status": "opted_in"}).get_json()["patient"]
        self.client.post("/api/patients", headers=self.headers_a, json={"full_name": "Secret Carol", "phone_number": "9841000003", "department": "General", "consent_status": "opted_out"})
        self.client.post("/api/patients", headers=self.headers_b, json={"full_name": "Beta Dave", "phone_number": "9842000001", "department": "General", "consent_status": "opted_in"})

        tpl_a = self.client.post("/api/templates", headers=self.headers_a, json={"name": "p8_tpl_a", "body_text": "Hi {{1}}", "approval_status": "APPROVED"}).get_json()["template"]
        c_recent = self.client.post("/api/campaigns", headers=self.headers_a, json={"name": "Recent A", "template_id": tpl_a["id"], "patient_ids": [pa1["id"], pa2["id"]]}).get_json()["campaign"]
        c_old = self.client.post("/api/campaigns", headers=self.headers_a, json={"name": "Old A", "template_id": tpl_a["id"], "patient_ids": [pa1["id"]]}).get_json()["campaign"]

        old_dt = (datetime.now(timezone.utc) - timedelta(days=60)).strftime("%Y-%m-%d %H:%M:%S")
        with db_cursor(commit=True) as cur:
            cur.execute(
                "UPDATE campaigns SET status = 'completed', sent_count = 4, delivered_count = 3, read_count = 2, failed_count = 1, simulated_count = 5 WHERE id = %s",
                (c_recent["id"],),
            )
            cur.execute(
                "UPDATE campaigns SET status = 'completed', sent_count = 10, delivered_count = 10, created_at = %s WHERE id = %s",
                (old_dt, c_old["id"]),
            )
            # Log real sent/delivered and simulated send — simulated MUST NOT appear in real 'sent' trend count!
            cur.execute(
                "INSERT INTO message_logs (hospital_id, campaign_id, direction, event_type, status, is_simulated) VALUES (%s, %s, 'outbound', 'send_attempt', 'sent', FALSE)",
                (self.hid_a, c_recent["id"]),
            )
            cur.execute(
                "INSERT INTO message_logs (hospital_id, campaign_id, direction, event_type, status, is_simulated) VALUES (%s, %s, 'webhook_status', 'delivered', 'delivered', FALSE)",
                (self.hid_a, c_recent["id"]),
            )
            cur.execute(
                "INSERT INTO message_logs (hospital_id, campaign_id, direction, event_type, status, is_simulated) VALUES (%s, %s, 'outbound', 'simulated_send', 'simulated', TRUE)",
                (self.hid_a, c_recent["id"]),
            )

        # Last 7 days excludes c_old (60d old) and ignores spoofed hospital_id=B query param!
        ov7 = self.client.get(f"/api/analytics/overview?days=7&hospital_id={self.hid_b}", headers=self.headers_a).get_json()
        self.assertEqual(ov7["totals"]["total_patients"], 3)
        self.assertEqual(ov7["totals"]["subscribed_patients"], 2)
        self.assertEqual(ov7["totals"]["unsubscribed_patients"], 1)
        self.assertEqual(ov7["totals"]["total_campaigns"], 1)
        self.assertEqual(ov7["totals"]["total_sent"], 4)
        self.assertEqual(ov7["totals"]["total_delivered"], 3)
        self.assertEqual(ov7["totals"]["delivery_rate"], 75.0)
        self.assertEqual(ov7["totals"]["read_rate"], 50.0)
        self.assertEqual(ov7["totals"]["failure_rate"], 20.0)
        self.assertEqual(ov7["totals"]["total_simulated"], 5)
        self.assertTrue(ov7["totals"]["has_delivery_data"])
        self.assertEqual(ov7["delivery_trends"][0]["sent"], 1)
        self.assertEqual(ov7["delivery_trends"][0]["delivered"], 1)
        self.assertEqual(ov7["delivery_trends"][0]["simulated"], 1)

        # Last 90 days includes both c_recent and c_old
        ov90 = self.client.get("/api/analytics/overview?days=90", headers=self.headers_a).get_json()
        self.assertEqual(ov90["totals"]["total_campaigns"], 2)
        self.assertEqual(ov90["totals"]["total_sent"], 14)

        # Hospital B sees ONLY its own counts (0 campaigns, 1 patient)
        ov_b = self.client.get("/api/analytics/overview?days=90", headers=self.headers_b).get_json()
        self.assertEqual(ov_b["totals"]["total_patients"], 1)
        self.assertEqual(ov_b["totals"]["total_campaigns"], 0)
        self.assertEqual(self.client.get(f"/api/analytics/campaigns/{c_recent['id']}", headers=self.headers_b).status_code, 404)
        self.assertEqual(self.client.get(f"/api/analytics/campaigns/{c_recent['id']}/export", headers=self.headers_b).status_code, 404)

    def test_platform_analytics_privacy_audit_logs_redaction_and_rbac(self):
        # Save a secret credential & seed a patient name that MUST NEVER leak to Platform Admin
        self.client.post("/api/patients", headers=self.headers_a, json={"full_name": "Confidential Patient Z", "phone_number": "9849998888", "consent_status": "opted_in"})
        self.client.put(
            "/api/whatsapp/config",
            headers=self.headers_a,
            json={"waba_id": "WABA_PRIV", "phone_number_id": "PNID_PRIV", "access_token": "MEGA_SECRET_TOKEN_P8", "app_secret": "MEGA_APP_SECRET_P8"},
        )
        # Insert legacy-style audit row with unredacted secret key to test read-time sanitization
        with db_cursor(commit=True) as cur:
            cur.execute(
                "INSERT INTO admin_audit_logs (admin_id, hospital_id, action, resource_type, details_json) VALUES (NULL, %s, 'whatsapp.legacy', 'config', %s)",
                (self.hid_a, json.dumps({"access_token": "RAW_LEGACY_LEAK_TOKEN", "safe_note": "ok"})),
            )

        # RBAC: Hospital users cannot access platform analytics/audit logs
        for hdrs in (self.headers_a, self.headers_staff):
            self.assertEqual(self.client.get("/api/platform/analytics", headers=hdrs).status_code, 403)
            self.assertEqual(self.client.get("/api/platform/audit-logs", headers=hdrs).status_code, 403)

        # RBAC: Hospital Staff cannot inspect/export campaign-level analytics; Platform Admin cannot access hospital overview
        self.assertEqual(self.client.get("/api/analytics/campaigns/1", headers=self.headers_staff).status_code, 403)
        self.assertEqual(self.client.get("/api/analytics/campaigns/1/export", headers=self.headers_staff).status_code, 403)
        self.assertEqual(self.client.get("/api/analytics/overview", headers=self.platform_headers).status_code, 403)

        # Platform Analytics aggregates cleanly with ZERO PII or secrets
        pa = self.client.get("/api/platform/analytics?days=30", headers=self.platform_headers)
        self.assertEqual(pa.status_code, 200, pa.get_json())
        pa_text = pa.get_data(as_text=True)
        for forbidden in ("Confidential Patient Z", "9849998888", "MEGA_SECRET_TOKEN_P8", "MEGA_APP_SECRET_P8", "PNID_PRIV", "WABA_PRIV"):
            self.assertNotIn(forbidden, pa_text)
        pt = pa.get_json()["platform_totals"]
        self.assertEqual(pt["total_hospitals"], 2)
        self.assertEqual(pt["active_hospitals"], 2)
        self.assertEqual(pt["whatsapp_configured_hospitals"], 1)

        # Filter by search
        filtered = self.client.get("/api/platform/analytics?search=Summit", headers=self.platform_headers).get_json()
        self.assertEqual(len(filtered["hospital_usage"]), 1)
        self.assertEqual(filtered["hospital_usage"][0]["official_name"], "Summit Medical")

        # Audit logs pagination, category filtering & read-time secret redaction
        al = self.client.get("/api/platform/audit-logs?category=whatsapp&limit=10&page=1", headers=self.platform_headers)
        self.assertEqual(al.status_code, 200, al.get_json())
        al_text = al.get_data(as_text=True)
        self.assertNotIn("RAW_LEGACY_LEAK_TOKEN", al_text)
        self.assertIn("[REDACTED]", al_text)
        self.assertGreaterEqual(al.get_json()["pagination"]["total"], 1)
        self.assertTrue(all(r["category"] == "whatsapp" for r in al.get_json()["logs"]))


if __name__ == "__main__":
    unittest.main()
