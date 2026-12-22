"""Phase 1 acceptance tests: Login, Full Hospital Registration, 3-Step OTP Recovery,
Local Demo OTP vs Production guards, SMTP_USERNAME compatibility, and Audit hospital_id.
"""

from datetime import datetime, timedelta, timezone
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

import jwt

from config.settings import Config
from database.db import db_cursor, reset_pools
from database.setup_test_db import TEST_DB_NAME, ensure_test_database

if TEST_DB_NAME == os.getenv("DB_NAME", "hospital_campaign"):
    raise RuntimeError("Refusing to run test suite against live database!")

Config.DB_NAME = TEST_DB_NAME
reset_pools()

from app import create_app
from services.rate_limiter import limiter


class Phase1AuthTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_test_database()
        cls.tmp_storage = tempfile.mkdtemp(prefix="hospivexa_phase1_auth_")
        cls.tmp_mailbox = os.path.join(cls.tmp_storage, "local_mailbox")
        cls.app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "APP_ENV": "development",
                "PRIVATE_STORAGE_DIR": cls.tmp_storage,
                "LOCAL_MAILBOX_DIR": cls.tmp_mailbox,
                "LOCAL_EMAIL_PREVIEW": True,
                "SMTP_HOST": "",
                "SMTP_FROM_EMAIL": "",
                "PASSWORD_RESET_OTP_TTL_MINUTES": 5,
                "PASSWORD_RESET_OTP_MAX_ATTEMPTS": 5,
                "PASSWORD_RESET_OTP_RESEND_COOLDOWN_SECONDS": 60,
            },
        )
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_storage, ignore_errors=True)

    def setUp(self):
        limiter.reset()
        shutil.rmtree(self.tmp_mailbox, ignore_errors=True)
        self._truncate_all()

        # Bootstrap Platform Admin
        res = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Platform Admin",
                "email": "platform@hospivexa.local",
                "password": "Strong@Password1!",
            },
        )
        self.assertEqual(res.status_code, 201, res.get_json())
        self.platform_token = res.get_json()["access_token"]
        self.platform_headers = {"Authorization": f"Bearer {self.platform_token}"}

    def _truncate_all(self):
        with db_cursor(commit=True) as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS = 0")
            for table in (
                "dispatch_jobs",
                "admin_audit_logs",
                "revoked_tokens",
                "password_reset_otps",
                "email_verification_tokens",
                "password_reset_tokens",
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

    def _register_hospital(self, email="alpha@hosp.local", name="Alpha Hospital", **overrides):
        payload = {
            "hospital_name": name,
            "hospital_type": "Multispeciality Hospital",
            "email": email,
            "mobile_number": "+919810000001",
            "address": "12 MG Road",
            "city": "Pune",
            "state": "Maharashtra",
            "registration_number": "MH/CEA/2026/001",
            "full_name": "Dr. Alpha Rao",
            "representative_designation": "Medical Superintendent",
            "representative_email": "rep@hosp.local",
            "representative_phone": "+919810000002",
            "password": "Strong@Password1!",
            "confirm_password": "Strong@Password1!",
            "accepted_terms": True,
            "accepted_privacy": True,
        }
        payload.update(overrides)
        return self.client.post("/api/hospitals/register", json=payload)

    def _get_latest_preview_otp(self):
        res = self.client.get(
            "/api/auth/dev/email-previews",
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
        )
        self.assertEqual(res.status_code, 200, res.get_json())
        previews = res.get_json()["previews"]
        otp_items = [p for p in previews if p.get("category") == "password_reset_otp"]
        self.assertTrue(otp_items, "Expected captured LOCAL DEMO OTP preview")
        return otp_items[0]["demo_otp"]

    # ------------------------------------------------------------------
    # Registration tests
    # ------------------------------------------------------------------
    def test_hospital_registration_fields_validation_and_pending_state(self):
        # Missing required fields
        r_missing = self.client.post("/api/hospitals/register", json={"hospital_name": "Only Name"})
        self.assertEqual(r_missing.status_code, 400)

        # Invalid email
        r_email = self._register_hospital(email="not-an-email")
        self.assertEqual(r_email.status_code, 400)

        # Weak password
        r_weak = self._register_hospital(password="weak", confirm_password="weak")
        self.assertEqual(r_weak.status_code, 400)

        # Legal acceptance required
        r_terms = self._register_hospital(accepted_terms=False)
        self.assertEqual(r_terms.status_code, 400)
        r_priv = self._register_hospital(accepted_privacy=False)
        self.assertEqual(r_priv.status_code, 400)

        # Successful registration with full hospital + representative profile
        ok = self._register_hospital()
        self.assertEqual(ok.status_code, 201, ok.get_json())
        data = ok.get_json()
        self.assertEqual(data["hospital"]["verification_status"], "active")
        self.assertFalse(data["admin"]["email_verified"])
        self.assertEqual(data["admin"]["role"], "admin")
        self.assertEqual(data["hospital"]["profile"]["hospital_type"], "Multispeciality Hospital")
        self.assertEqual(data["hospital"]["profile"]["city"], "Pune")
        self.assertEqual(data["hospital"]["profile"]["state"], "Maharashtra")
        self.assertEqual(data["hospital"]["profile"]["registration_number"], "MH/CEA/2026/001")
        self.assertEqual(data["hospital"]["profile"]["representative_designation"], "Medical Superintendent")
        self.assertEqual(data["hospital"]["profile"]["representative_email"], "rep@hosp.local")

        # Password stored as scrypt hash (never plaintext)
        with db_cursor() as cur:
            cur.execute("SELECT password_hash FROM admins WHERE email = %s", ("alpha@hosp.local",))
            pw_hash = cur.fetchone()["password_hash"]
        self.assertTrue(pw_hash.startswith("scrypt:"), pw_hash[:20])

        # Duplicate email rejected
        dup = self._register_hospital(hospital_name="Another Name")
        self.assertEqual(dup.status_code, 409)

        # Public Platform Admin registration blocked once initialized
        pub_admin = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Attacker",
                "email": "evil@hospivexa.local",
                "password": "Strong@Password1!",
                "role": "super_admin",
            },
        )
        self.assertEqual(pub_admin.status_code, 401)

    # ------------------------------------------------------------------
    # Login & session tests
    # ------------------------------------------------------------------
    def test_login_states_remember_me_revocation_and_audit_hospital_id(self):
        reg = self._register_hospital()
        self.assertEqual(reg.status_code, 201)
        hid = reg.get_json()["hospital"]["id"]

        # Unknown email & wrong password
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"email": "missing@hosp.local", "password": "Strong@Password1!"},
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"email": "alpha@hosp.local", "password": "WrongPassword1!"},
            ).status_code,
            401,
        )

        # Unverified email + pending hospital login reports honest status_notice
        login_pending = self.client.post(
            "/api/auth/login",
            json={"email": "alpha@hosp.local", "password": "Strong@Password1!", "remember_me": True},
        )
        self.assertEqual(login_pending.status_code, 200)
        lp_data = login_pending.get_json()
        self.assertIn("not verified", lp_data.get("status_notice", "").lower())
        tok = lp_data["access_token"]
        decoded = jwt.decode(tok, options={"verify_signature": False})
        self.assertTrue(decoded.get("rm"))

        # Verify workspace blocked (403) while unverified/pending
        self.assertEqual(
            self.client.get("/api/patients", headers={"Authorization": f"Bearer {tok}"}).status_code,
            403,
        )

        # Audit log records correct hospital_id for hospital event and NULL for Platform Admin
        with db_cursor() as cur:
            cur.execute(
                "SELECT hospital_id FROM admin_audit_logs WHERE action = 'auth.login_success' ORDER BY id DESC LIMIT 1"
            )
            self.assertEqual(cur.fetchone()["hospital_id"], hid)
            cur.execute(
                "SELECT hospital_id FROM admin_audit_logs WHERE action = 'admin.registered' ORDER BY id ASC LIMIT 1"
            )
            self.assertIsNone(cur.fetchone()["hospital_id"])

        # Mark email verified -> self-service login succeeds with NO pending-approval blocker!
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE admins SET email_verified = TRUE WHERE email = %s", ("alpha@hosp.local",))
        login_verified = self.client.post(
            "/api/auth/login",
            json={"email": "alpha@hosp.local", "password": "Strong@Password1!"},
        )
        self.assertEqual(login_verified.status_code, 200)
        self.assertIsNone(login_verified.get_json().get("status_notice"))
        # Workspace routes immediately accessible without Platform Admin approval
        v_tok = login_verified.get_json()["access_token"]
        self.assertEqual(
            self.client.get("/api/patients", headers={"Authorization": f"Bearer {v_tok}"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/api/templates", headers={"Authorization": f"Bearer {v_tok}"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/api/campaigns", headers={"Authorization": f"Bearer {v_tok}"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/api/analytics/overview", headers={"Authorization": f"Bearer {v_tok}"}).status_code,
            200,
        )

        # Suspend hospital -> login shows suspended notice and workspace remains 403
        self.assertEqual(
            self.client.patch(
                f"/api/platform/hospitals/{hid}/status",
                headers=self.platform_headers,
                json={"status": "suspended", "reason": "Audit check"},
            ).status_code,
            200,
        )
        login_susp = self.client.post(
            "/api/auth/login",
            json={"email": "alpha@hosp.local", "password": "Strong@Password1!"},
        )
        self.assertEqual(login_susp.status_code, 200)
        self.assertIn("suspended", login_susp.get_json().get("status_notice", "").lower())

        # Logout revokes current token
        susp_tok = login_susp.get_json()["access_token"]
        self.assertEqual(
            self.client.post("/api/auth/logout", headers={"Authorization": f"Bearer {susp_tok}"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {susp_tok}"}).status_code,
            401,
        )

        # Deactivated account rejected (403)
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE admins SET is_active = FALSE WHERE email = %s", ("alpha@hosp.local",))
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"email": "alpha@hosp.local", "password": "Strong@Password1!"},
            ).status_code,
            403,
        )

    # ------------------------------------------------------------------
    # 3-Step OTP Password Recovery tests
    # ------------------------------------------------------------------
    def test_otp_flow_full_lifecycle_and_session_revocation(self):
        reg = self._register_hospital()
        old_token = reg.get_json()["access_token"]

        # Enumeration protection: identical response for known and unknown emails
        r_known = self.client.post(
            "/api/auth/forgot-password/request-otp",
            json={"email": "alpha@hosp.local"},
        )
        r_unknown = self.client.post(
            "/api/auth/forgot-password/request-otp",
            json={"email": "nobody@hosp.local"},
        )
        self.assertEqual(r_known.status_code, 200)
        self.assertEqual(r_unknown.status_code, 200)
        self.assertEqual(r_known.get_json(), r_unknown.get_json())
        # Never expose OTP directly in API response!
        self.assertNotIn("otp", r_known.get_json())
        self.assertNotIn("demo_otp", r_known.get_json())

        otp1 = self._get_latest_preview_otp()
        self.assertRegex(otp1, r"^\d{6}$")

        # Verify OTP is stored hashed, never plaintext
        with db_cursor() as cur:
            cur.execute("SELECT otp_hash FROM password_reset_otps ORDER BY id DESC LIMIT 1")
            stored_hash = cur.fetchone()["otp_hash"]
        self.assertNotIn(otp1, stored_hash)
        self.assertIn("$", stored_hash)

        # Resend within cooldown does NOT invalidate otp1 or issue a new OTP
        self.client.post("/api/auth/forgot-password/request-otp", json={"email": "alpha@hosp.local"})
        with db_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM password_reset_otps")
            self.assertEqual(cur.fetchone()["cnt"], 1)

        # Simulate cooldown elapsed -> resend invalidates otp1 and issues otp2
        with db_cursor(commit=True) as cur:
            past = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=5)
            cur.execute("UPDATE password_reset_otps SET resend_available_at = %s", (past,))

        self.client.post("/api/auth/forgot-password/request-otp", json={"email": "alpha@hosp.local"})
        otp2 = self._get_latest_preview_otp()
        with db_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt, SUM(used_at IS NOT NULL) AS used_cnt FROM password_reset_otps")
            row = cur.fetchone()
        self.assertEqual(row["cnt"], 2)
        self.assertEqual(int(row["used_cnt"]), 1)

        # Wrong OTP increments attempts (leave valid for success)
        wrong = "000000" if otp2 != "000000" else "999999"
        v_bad = self.client.post(
            "/api/auth/forgot-password/verify-otp",
            json={"email": "alpha@hosp.local", "otp": wrong},
        )
        self.assertEqual(v_bad.status_code, 400)
        self.assertEqual(v_bad.get_json()["details"]["attempts_remaining"], 4)

        # Verify valid otp2
        v_ok = self.client.post(
            "/api/auth/forgot-password/verify-otp",
            json={"email": "alpha@hosp.local", "otp": otp2},
        )
        self.assertEqual(v_ok.status_code, 200, v_ok.get_json())
        reset_token = v_ok.get_json()["reset_token"]

        # Reused OTP rejected
        v_reuse = self.client.post(
            "/api/auth/forgot-password/verify-otp",
            json={"email": "alpha@hosp.local", "otp": otp2},
        )
        self.assertEqual(v_reuse.status_code, 400)
        self.assertEqual(v_reuse.get_json()["details"]["reason"], "reused")

        # Complete Step 3 password reset
        reset_res = self.client.post(
            "/api/auth/forgot-password/reset-password",
            json={
                "reset_token": reset_token,
                "new_password": "NewStrong@Password2!",
                "confirm_password": "NewStrong@Password2!",
            },
        )
        self.assertEqual(reset_res.status_code, 200, reset_res.get_json())

        # Reused reset_token rejected
        self.assertEqual(
            self.client.post(
                "/api/auth/forgot-password/reset-password",
                json={
                    "reset_token": reset_token,
                    "new_password": "Third@Password3!",
                    "confirm_password": "Third@Password3!",
                },
            ).status_code,
            400,
        )

        # Old JWT session immediately revoked!
        self.assertEqual(
            self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code,
            401,
        )

        # Old password rejected, new password accepted
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"email": "alpha@hosp.local", "password": "Strong@Password1!"},
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"email": "alpha@hosp.local", "password": "NewStrong@Password2!"},
            ).status_code,
            200,
        )

    def test_otp_expired_and_max_attempts(self):
        self._register_hospital()

        # Expired OTP
        self.client.post("/api/auth/forgot-password/request-otp", json={"email": "alpha@hosp.local"})
        otp = self._get_latest_preview_otp()
        with db_cursor(commit=True) as cur:
            expired = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=1)
            cur.execute("UPDATE password_reset_otps SET expires_at = %s", (expired,))
        v_exp = self.client.post(
            "/api/auth/forgot-password/verify-otp",
            json={"email": "alpha@hosp.local", "otp": otp},
        )
        self.assertEqual(v_exp.status_code, 400)
        self.assertEqual(v_exp.get_json()["details"]["reason"], "expired")

        # Request fresh OTP and exhaust max attempts (5)
        self.client.post("/api/auth/forgot-password/request-otp", json={"email": "alpha@hosp.local"})
        fresh_otp = self._get_latest_preview_otp()
        wrong = "111111" if fresh_otp != "111111" else "222222"
        for i in range(4):
            r = self.client.post(
                "/api/auth/forgot-password/verify-otp",
                json={"email": "alpha@hosp.local", "otp": wrong},
            )
            self.assertEqual(r.status_code, 400, f"attempt {i+1}")
        r_lock = self.client.post(
            "/api/auth/forgot-password/verify-otp",
            json={"email": "alpha@hosp.local", "otp": wrong},
        )
        self.assertEqual(r_lock.status_code, 429)
        self.assertEqual(r_lock.get_json()["details"]["reason"], "max_attempts")

        # Even the real OTP is rejected after lock
        r_after = self.client.post(
            "/api/auth/forgot-password/verify-otp",
            json={"email": "alpha@hosp.local", "otp": fresh_otp},
        )
        self.assertEqual(r_after.status_code, 400)

    def test_production_rejects_local_preview_and_dummy_otp(self):
        self._register_hospital()
        with patch("config.settings.Config._USING_EPHEMERAL_SECRET", False), patch(
            "config.settings.Config._USING_EPHEMERAL_JWT_SECRET", False
        ), patch("config.settings.Config._USING_EPHEMERAL_ENCRYPTION_KEY", False):
            prod_app = create_app(
                start_scheduler=False,
                config_overrides={
                    "TESTING": True,
                    "APP_ENV": "production",
                    "DEBUG": False,
                    "SIMULATED_WHATSAPP_DISPATCH": False,
                    "LOCAL_EMAIL_PREVIEW": False,
                    "ALLOW_UNSIGNED_WEBHOOKS": False,
                    "DB_NAME": "hospital_campaign_prod",
                    "SECRET_KEY": "A" * 40,
                    "JWT_SECRET_KEY": "B" * 40,
                    "SMTP_HOST": "",
                    "SMTP_FROM_EMAIL": "",
                },
            )
            prod_client = prod_app.test_client()

            # Local preview mailbox strictly disabled (404) in production
            self.assertEqual(
                prod_client.get(
                    "/api/auth/dev/email-previews",
                    environ_base={"REMOTE_ADDR": "127.0.0.1"},
                ).status_code,
                404,
            )
            # OTP request without SMTP honestly returns 503 (never falls back to dummy OTP)
            self.assertEqual(
                prod_client.post(
                    "/api/auth/forgot-password/request-otp",
                    json={"email": "alpha@hosp.local"},
                ).status_code,
                503,
            )
            # Predictable dummy OTP rejected
            self.assertEqual(
                prod_client.post(
                    "/api/auth/forgot-password/verify-otp",
                    json={"email": "alpha@hosp.local", "otp": "123456"},
                ).status_code,
                400,
            )

        # Runtime validator refuses LOCAL_EMAIL_PREVIEW=True in production
        with self.assertRaises(RuntimeError):
            Config.validate_runtime_config({
                "APP_ENV": "production",
                "LOCAL_EMAIL_PREVIEW": True,
                "DB_NAME": "hospital_campaign_prod",
            })


if __name__ == "__main__":
    unittest.main()
