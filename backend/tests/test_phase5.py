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
            "hospital_profiles",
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

    def test_registration_and_local_email_preview_lifecycle(self):
        import tempfile
        from pathlib import Path
        from services.token_service import create_email_verification_token, create_password_reset_token

        with tempfile.TemporaryDirectory() as tmp_dir:
            self.app.config["LOCAL_EMAIL_PREVIEW"] = True
            self.app.config["LOCAL_MAILBOX_DIR"] = str(Path(tmp_dir) / "mailbox")
            self.app.config["SMTP_HOST"] = ""
            self.app.config["SMTP_FROM_EMAIL"] = ""

            # 1. Invalid registration input returns 400 clearly
            bad_reg = self.client.post(
                "/api/hospitals/register",
                json={"hospital_name": "Bad", "full_name": "Test", "email": "not-an-email"},
            )
            self.assertEqual(bad_reg.status_code, 400)

            # 2. Valid registration creates hospital, profile, admin, legal acceptances & captures local preview
            reg = self.client.post(
                "/api/hospitals/register",
                json={
                    "hospital_name": "Preview Care Hospital",
                    "full_name": "Dr. Preview",
                    "email": "preview@care.local",
                    "mobile_number": "+919876501234",
                    "password": "StrongPassword@123",
                    "confirm_password": "StrongPassword@123",
                    "accepted_terms": True,
                    "accepted_privacy": True,
                },
            )
            self.assertEqual(reg.status_code, 201)
            reg_data = reg.get_json()
            self.assertFalse(reg_data["email_sent"])
            self.assertTrue(reg_data["email_captured_locally"])
            self.assertEqual(reg_data["email_mode"], "local_email_preview")
            self.assertIn("LOCAL EMAIL PREVIEW", reg_data["email_notice"])
            self.assertEqual(reg_data["admin"]["hospital_name"], "Preview Care Hospital")
            self.assertEqual(reg_data["admin"]["hospital_verification_status"], "pending")
            self.assertEqual(reg_data["admin"]["mobile_number"], "+919876501234")
            self.assertNotIn("token=", str(reg_data["email_notice"]))

            # 3. Duplicate email registration returns 409 clearly
            dup = self.client.post(
                "/api/hospitals/register",
                json={
                    "hospital_name": "Another Hospital",
                    "full_name": "Dr. Dup",
                    "email": "preview@care.local",
                    "mobile_number": "+919876509999",
                    "password": "StrongPassword@123",
                    "confirm_password": "StrongPassword@123",
                    "accepted_terms": True,
                    "accepted_privacy": True,
                },
            )
            self.assertEqual(dup.status_code, 409)

            # 4. Local email preview mailbox (localhost only) returns verification link
            previews_res = self.client.get(
                "/api/auth/dev/email-previews",
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            )
            self.assertEqual(previews_res.status_code, 200)
            previews = previews_res.get_json()["previews"]
            self.assertEqual(len(previews), 1)
            self.assertEqual(previews[0]["category"], "email_verification")
            self.assertFalse(previews[0]["delivered"])
            verify_token = previews[0]["action_url"].split("token=")[1]

            # Non-localhost caller is blocked with 403
            remote_blocked = self.client.get(
                "/api/auth/dev/email-previews",
                environ_base={"REMOTE_ADDR": "203.0.113.10"},
            )
            self.assertEqual(remote_blocked.status_code, 403)

            # 5. Verification link verifies the account once; replay fails
            v_ok = self.client.post("/api/auth/verify-email", json={"token": verify_token})
            self.assertEqual(v_ok.status_code, 200)
            v_replay = self.client.post("/api/auth/verify-email", json={"token": verify_token})
            self.assertEqual(v_replay.status_code, 400)

            # Expired verification token is rejected
            with self.app.app_context():
                exp_vt, _ = create_email_verification_token(reg_data["admin"]["id"], ttl_hours=-1)
            self.assertEqual(
                self.client.post("/api/auth/verify-email", json={"token": exp_vt}).status_code,
                400,
            )

            # 6. Password recovery captures reset preview non-enumeratingly
            fp_exists = self.client.post("/api/auth/forgot-password", json={"email": "preview@care.local"})
            fp_missing = self.client.post("/api/auth/forgot-password", json={"email": "missing@care.local"})
            self.assertEqual(fp_exists.status_code, 200)
            self.assertEqual(fp_missing.status_code, 200)
            self.assertEqual(fp_exists.get_json(), fp_missing.get_json())
            self.assertFalse(fp_exists.get_json()["email_sent"])
            self.assertTrue(fp_exists.get_json()["email_captured_locally"])

            previews2 = self.client.get(
                "/api/auth/dev/email-previews",
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
            ).get_json()["previews"]
            reset_item = next(p for p in previews2 if p["category"] == "password_reset")
            reset_token = reset_item["action_url"].split("token=")[1]

            # 7. Reset token works once; replay and expired token fail
            r_ok = self.client.post(
                "/api/auth/reset-password",
                json={"token": reset_token, "new_password": "UpdatedPassword@456"},
            )
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(
                self.client.post(
                    "/api/auth/reset-password",
                    json={"token": reset_token, "new_password": "AnotherPassword@789"},
                ).status_code,
                400,
            )
            with self.app.app_context():
                exp_rt, _ = create_password_reset_token(reg_data["admin"]["id"], ttl_minutes=-1)
            self.assertEqual(
                self.client.post(
                    "/api/auth/reset-password",
                    json={"token": exp_rt, "new_password": "AnotherPassword@789"},
                ).status_code,
                400,
            )

            # 8. Production mode COMPLETELY disables local email preview
            self.assertFalse(
                Config.is_local_email_preview_enabled(
                    {"APP_ENV": "production", "LOCAL_EMAIL_PREVIEW": True}
                )
            )
            with self.assertRaises(RuntimeError):
                Config.validate_runtime_config(
                    {
                        "APP_ENV": "production",
                        "DB_NAME": "hospital_campaign_prod",
                        "LOCAL_EMAIL_PREVIEW": True,
                        "CORS_ORIGINS": ["https://app.example.com"],
                    }
                )
            self.app.config["APP_ENV"] = "production"
            self.assertEqual(
                self.client.get(
                    "/api/auth/dev/email-previews",
                    environ_base={"REMOTE_ADDR": "127.0.0.1"},
                ).status_code,
                404,
            )


if __name__ == "__main__":
    unittest.main()
