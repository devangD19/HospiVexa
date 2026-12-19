import os
import unittest
from unittest.mock import patch

from config.settings import Config

TEST_DB_NAME = "hospital_campaign_test"
ORIGINAL_DB_NAME = os.getenv("DB_NAME", "hospital_campaign")
if TEST_DB_NAME == ORIGINAL_DB_NAME:
    raise RuntimeError("Refusing to run test suite against live database!")

Config.DB_NAME = TEST_DB_NAME
Config.TESTING = True

from app import create_app
from database.db import db_cursor, reset_pools
from database.setup_test_db import ensure_test_database
from services.whatsapp_service import validate_hospital_whatsapp_config


def _reset_tables():
    with db_cursor(commit=True, database=TEST_DB_NAME) as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS = 0")
        for tbl in (
            "dispatch_jobs",
            "message_logs",
            "campaign_recipients",
            "campaigns",
            "whatsapp_templates",
            "patient_segments",
            "patient_tags",
            "consent_audit_logs",
            "patients",
            "hospital_whatsapp_configs",
            "hospital_verifications",
            "hospital_documents",
            "legal_acceptances",
            "email_verification_tokens",
            "password_reset_tokens",
            "admins",
            "hospitals",
        ):
            cur.execute(f"TRUNCATE TABLE {tbl}")
        cur.execute("SET FOREIGN_KEY_CHECKS = 1")


class Phase5EnvironmentAndSimulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reset_pools()
        Config.DB_NAME = TEST_DB_NAME
        ensure_test_database()

    def setUp(self):
        reset_pools()
        Config.DB_NAME = TEST_DB_NAME
        _reset_tables()
        self.app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "APP_ENV": "demo",
                "FLASK_ENV": "demo",
                "DB_NAME": TEST_DB_NAME,
                "SIMULATED_WHATSAPP_DISPATCH": True,
                "ALLOW_UNSIGNED_WEBHOOKS": False,
                "SMTP_HOST": "",
                "SMTP_FROM_EMAIL": "",
            },
        )
        self.client = self.app.test_client()

    def test_environment_separation_guards(self):
        # Demo MUST refuse non-demo DB name
        with self.assertRaises(RuntimeError):
            Config.validate_runtime_config(
                {"APP_ENV": "demo", "DB_NAME": "hospital_campaign", "TESTING": False}
            )

        # Demo with *_demo DB passes
        Config.validate_runtime_config(
            {"APP_ENV": "demo", "DB_NAME": "hospital_campaign_demo", "TESTING": False, "CORS_ORIGINS": ["http://localhost:5173"]}
        )

        # Production rejects simulated WhatsApp dispatch, debug, and demo DB
        with self.assertRaises(RuntimeError) as ctx:
            Config.validate_runtime_config(
                {
                    "APP_ENV": "production",
                    "DB_NAME": "hospital_campaign_demo",
                    "DEBUG": True,
                    "SIMULATED_WHATSAPP_DISPATCH": True,
                    "ALLOW_UNSIGNED_WEBHOOKS": True,
                    "CORS_ORIGINS": ["https://app.example.com"],
                }
            )
        msg = str(ctx.exception)
        self.assertIn("FLASK_DEBUG must be false", msg)
        self.assertIn("SIMULATED_WHATSAPP_DISPATCH must be false", msg)
        self.assertIn("non-production DB_NAME", msg)
        self.assertIn("ALLOW_UNSIGNED_WEBHOOKS must be false", msg)

        # Production helper never allows simulation even if flag is somehow True
        self.assertFalse(
            Config.is_simulated_whatsapp(
                {"APP_ENV": "production", "SIMULATED_WHATSAPP_DISPATCH": True}
            )
        )

    def test_api_info_reports_demo_and_simulated_flags(self):
        res = self.client.get("/api/info")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["environment"], "demo")
        self.assertTrue(data["demo_mode"])
        self.assertTrue(data["simulated_whatsapp"])
        self.assertFalse(data["email_configured"])

    def test_simulated_dispatch_preserves_consent_approval_and_never_calls_meta(self):
        # Bootstrap hospital + verified admin directly in test DB
        with db_cursor(commit=True, database=TEST_DB_NAME) as cur:
            cur.execute(
                """
                INSERT INTO hospitals (official_name, official_email, verification_status, is_active)
                VALUES ('Demo Test Hospital', 'demo@test.local', 'verified', TRUE)
                """
            )
            hosp_id = cur.lastrowid

        reg = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Demo Admin",
                "email": "admin@demotest.local",
                "password": "StrongPassword@123",
            },
        )
        self.assertEqual(reg.status_code, 201)
        with db_cursor(commit=True, database=TEST_DB_NAME) as cur:
            cur.execute(
                "UPDATE admins SET hospital_id = %s, role = 'admin', email_verified = TRUE WHERE email = 'admin@demotest.local'",
                (hosp_id,),
            )

        login = self.client.post(
            "/api/auth/login",
            json={"email": "admin@demotest.local", "password": "StrongPassword@123"},
        )
        self.assertEqual(login.status_code, 200)
        headers = {"Authorization": f"Bearer {login.get_json()['access_token']}"}

        # Add one opted_in and one opted_out patient
        p_in = self.client.post(
            "/api/patients",
            headers=headers,
            json={"full_name": "Opted In Demo", "phone_number": "+919111111111", "consent_status": "opted_in"},
        )
        p_out = self.client.post(
            "/api/patients",
            headers=headers,
            json={"full_name": "Opted Out Demo", "phone_number": "+919222222222", "consent_status": "opted_out"},
        )
        self.assertEqual(p_in.status_code, 201)
        self.assertEqual(p_out.status_code, 201)

        tpl = self.client.post(
            "/api/templates",
            headers=headers,
            json={
                "name": "demo_notice",
                "category": "UTILITY",
                "language_code": "en",
                "body_text": "Hello {{1}}, welcome to our demo hospital.",
                "approval_status": "APPROVED",
            },
        )
        self.assertEqual(tpl.status_code, 201)
        tpl_id = tpl.get_json()["template"]["id"]

        camp = self.client.post(
            "/api/campaigns",
            headers=headers,
            json={
                "name": "Simulated Demo Batch",
                "template_id": tpl_id,
                "target_department": "ALL",
                "template_variables": {"1": "{{patient.full_name}}"},
            },
        )
        self.assertEqual(camp.status_code, 201)
        camp_id = camp.get_json()["campaign"]["id"]

        # Must still require explicit approval before dispatch
        blocked = self.client.post(f"/api/campaigns/{camp_id}/send", headers=headers)
        self.assertEqual(blocked.status_code, 400)

        approved = self.client.post(f"/api/campaigns/{camp_id}/approve", headers=headers)
        self.assertEqual(approved.status_code, 200)

        # Ensure Meta Graph API is NEVER contacted during simulated dispatch or validation
        with patch("services.whatsapp_service.requests.post") as mock_post, patch(
            "services.whatsapp_service.requests.get"
        ) as mock_get:
            with self.app.app_context():
                val_res = validate_hospital_whatsapp_config(hosp_id)
                self.assertTrue(val_res["simulated"])
                self.assertEqual(val_res["status"], "simulated_demo_mode")

            sent = self.client.post(f"/api/campaigns/{camp_id}/send", headers=headers)
            self.assertEqual(sent.status_code, 200)
            mock_post.assert_not_called()
            mock_get.assert_not_called()

        detail = self.client.get(f"/api/campaigns/{camp_id}", headers=headers).get_json()["campaign"]
        self.assertEqual(detail["status"], "completed")
        self.assertEqual(detail["sent_count"], 0)
        self.assertEqual(detail["delivered_count"], 0)
        self.assertEqual(detail["simulated_count"], 1)

        with db_cursor(database=TEST_DB_NAME) as cur:
            cur.execute("SELECT status, is_simulated FROM message_logs WHERE campaign_id = %s", (camp_id,))
            logs = cur.fetchall()
            self.assertEqual(len(logs), 1)
            self.assertEqual(logs[0]["status"], "simulated")
            self.assertEqual(logs[0]["is_simulated"], 1)

            cur.execute("SELECT status FROM dispatch_jobs WHERE campaign_id = %s", (camp_id,))
            jobs = cur.fetchall()
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0]["status"], "simulated")

        # Analytics separates simulated count from real sent/delivered
        ov = self.client.get("/api/analytics/overview", headers=headers).get_json()
        self.assertEqual(ov["totals"]["total_sent"], 0)
        self.assertEqual(ov["totals"]["total_delivered"], 0)
        self.assertEqual(ov["totals"]["total_simulated"], 1)


if __name__ == "__main__":
    unittest.main()
