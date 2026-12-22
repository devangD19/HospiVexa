"""Isolated end-to-end API integration tests running strictly on hospital_campaign_test.

Sets up:
- Platform Admin (super_admin, hospital_id = NULL)
- Verified Test Hospital with Hospital Admin (admin)
"""

import hashlib
import hmac
import io
import json
import threading
import time
import unittest
from unittest.mock import patch

from config.settings import Config
from database.db import db_cursor, reset_pools
from database.setup_test_db import TEST_DB_NAME, ensure_test_database

_LIVE_DB_NAME = Config.DB_NAME
if TEST_DB_NAME == _LIVE_DB_NAME:
    raise RuntimeError("Refusing to run destructive test suite against live database!")

Config.DB_NAME = TEST_DB_NAME
Config.WHATSAPP_APP_SECRET = "test-webhook-secret-for-suite-only"
Config.ALLOW_UNSIGNED_WEBHOOKS = False
reset_pools()

from app import create_app
from services.rate_limiter import limiter


def _sign_body(raw_bytes, secret="test-webhook-secret-for-suite-only"):
    digest = hmac.new(secret.encode("utf-8"), raw_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class HospitalCampaignAPITestCase(unittest.TestCase):
    """End-to-end API integration tests against isolated hospital_campaign_test."""

    @classmethod
    def setUpClass(cls):
        if Config.DB_NAME != TEST_DB_NAME:
            raise RuntimeError(f"Safety check failed: DB_NAME={Config.DB_NAME!r}")
        ensure_test_database()
        cls.app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "WHATSAPP_APP_SECRET": "test-webhook-secret-for-suite-only",
                "ALLOW_UNSIGNED_WEBHOOKS": False,
                "CAMPAIGN_DISPATCH_RATE_DELAY_SECONDS": 0.0,
            },
        )
        cls.client = cls.app.test_client()

    def setUp(self):
        limiter.reset()
        self._truncate_test_tables()

        # 1. Bootstrap Platform Admin (super_admin, hospital_id=NULL)
        p_resp = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Suite PlatformAdmin",
                "email": "suite_super@hospital.local",
                "password": "StrongPassword123!",
            },
        )
        self.assertEqual(p_resp.status_code, 201, p_resp.get_json())
        self.platform_headers = {"Authorization": f"Bearer {p_resp.get_json()['access_token']}"}

        # 2. Register & verify a test hospital with Hospital Admin account
        reg = self.client.post(
            "/api/hospitals/register",
            json={
                "hospital_name": "Suite General Hospital",
                "full_name": "Suite HospitalAdmin",
                "email": "suite_admin@hospital.local",
                "mobile_number": "9900000001",
                "password": "Strong@Password1!",
                "confirm_password": "Strong@Password1!",
                "accepted_terms": True,
                "accepted_privacy": True,
            },
        )
        self.assertEqual(reg.status_code, 201, reg.get_json())
        self.hospital_id = reg.get_json()["hospital"]["id"]
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE admins SET email_verified = TRUE WHERE email = 'suite_admin@hospital.local'")
        self.assertEqual(
            self.client.patch(
                f"/api/platform/hospitals/{self.hospital_id}/status",
                headers=self.platform_headers,
                json={"status": "verified"},
            ).status_code,
            200,
        )
        self.token = reg.get_json()["access_token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def _truncate_test_tables(self):
        assert Config.DB_NAME == TEST_DB_NAME
        with db_cursor(commit=True) as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS = 0")
            for table in (
                "dispatch_jobs",
                "admin_audit_logs",
                "revoked_tokens",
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

    def _create_user(self, email, role):
        r = self.client.post(
            "/api/auth/register",
            headers=self.headers,
            json={
                "full_name": f"Test {role}",
                "email": email,
                "password": "StrongPassword123!",
                "role": role,
            },
        )
        self.assertEqual(r.status_code, 201, r.get_json())
        token = r.get_json()["access_token"]
        return r.get_json()["admin"], {"Authorization": f"Bearer {token}"}

    def test_health_info_and_security_headers(self):
        h = self.client.get("/health")
        self.assertEqual(h.status_code, 200)
        self.assertEqual(h.get_json()["database"], "connected")
        self.assertEqual(h.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(h.headers.get("X-Frame-Options"), "DENY")

        info = self.client.get("/api/info")
        self.assertEqual(info.status_code, 200)
        self.assertEqual(info.headers.get("Cache-Control"), "no-store")
        self.assertTrue(info.get_json()["webhook_signature_configured"])

    def test_auth_logout_revocation_and_login_rate_limit(self):
        me = self.client.get("/api/auth/me", headers=self.headers)
        self.assertEqual(me.status_code, 200)

        out = self.client.post("/api/auth/logout", headers=self.headers)
        self.assertEqual(out.status_code, 200)
        after = self.client.get("/api/auth/me", headers=self.headers)
        self.assertEqual(after.status_code, 401)

        limiter.reset()
        statuses = []
        for _ in range(Config.LOGIN_RATE_LIMIT_MAX + 1):
            r = self.client.post(
                "/api/auth/login",
                json={"email": "suite_admin@hospital.local", "password": "WrongPassword"},
            )
            statuses.append(r.status_code)
            if r.status_code == 429:
                self.assertIn("Retry-After", r.headers)
        self.assertEqual(statuses[-1], 429)

        with db_cursor() as cur:
            cur.execute("SELECT details_json FROM admin_audit_logs")
            for row in cur.fetchall():
                self.assertNotIn("WrongPassword", str(row["details_json"]))
                self.assertNotIn("Strong@Password1!", str(row["details_json"]))

    def test_first_admin_registration_race_condition(self):
        self._truncate_test_tables()
        results = []

        def _register(idx):
            client = self.app.test_client()
            resp = client.post(
                "/api/auth/register",
                json={
                    "full_name": f"Race Admin {idx}",
                    "email": f"race{idx}@hospital.local",
                    "password": "StrongPassword123!",
                },
            )
            results.append(resp.status_code)

        t1 = threading.Thread(target=_register, args=(1,))
        t2 = threading.Thread(target=_register, args=(2,))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertEqual(results.count(201), 1, results)
        self.assertEqual(results.count(401), 1, results)

    def test_rbac_permissions_and_admin_management(self):
        status_data = self.client.get("/api/auth/status").get_json()
        self.assertTrue(status_data["initialized"])
        self.assertFalse(status_data["email_configured"])
        self.assertTrue(status_data["local_email_preview_enabled"])
        self.assertTrue(status_data["password_reset_available"])
        self.assertTrue(status_data["multi_hospital_isolation"])
        self.assertEqual(
            {r["value"] for r in status_data["roles"]},
            {"super_admin", "admin", "campaign_manager", "staff"},
        )

        cm_user, cm_headers = self._create_user("cm@hospital.local", "campaign_manager")
        staff_user, staff_headers = self._create_user("staff@hospital.local", "staff")

        for email, pwd, expected_role, expected_label in [
            ("suite_super@hospital.local", "StrongPassword123!", "super_admin", "Platform Admin"),
            ("suite_admin@hospital.local", "Strong@Password1!", "admin", "Hospital Admin"),
            ("cm@hospital.local", "StrongPassword123!", "campaign_manager", "Campaign Manager"),
            ("staff@hospital.local", "StrongPassword123!", "staff", "Hospital Staff"),
        ]:
            login_res = self.client.post("/api/auth/login", json={"email": email, "password": pwd})
            self.assertEqual(login_res.status_code, 200)
            self.assertEqual(login_res.get_json()["admin"]["role"], expected_role)
            self.assertEqual(login_res.get_json()["admin"]["role_label"], expected_label)

        # Hospital Admin may create campaign_manager/staff, NOT admin/super_admin
        self.assertEqual(
            self.client.post(
                "/api/auth/register",
                headers=self.headers,
                json={"full_name": "Bad Esc", "email": "esc@hospital.local", "password": "StrongPassword123!", "role": "admin"},
            ).status_code,
            403,
        )
        # Role toggle bumps token_version immediately
        self.assertEqual(
            self.client.patch(f"/api/auth/admins/{staff_user['id']}", headers=self.headers, json={"role": "campaign_manager"}).status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/auth/me", headers=staff_headers).status_code, 401)
        self.assertEqual(
            self.client.patch(f"/api/auth/admins/{staff_user['id']}", headers=self.headers, json={"role": "staff"}).status_code,
            200,
        )
        staff_login = self.client.post("/api/auth/login", json={"email": "staff@hospital.local", "password": "StrongPassword123!"})
        staff_headers = {"Authorization": f"Bearer {staff_login.get_json()['access_token']}"}

        # Hospital Staff: read, add, update, and record patient consent allowed; delete/staff-mgmt/campaigns blocked
        self.assertEqual(self.client.get("/api/patients", headers=staff_headers).status_code, 200)
        staff_p = self.client.post(
            "/api/patients",
            headers=staff_headers,
            json={"full_name": "Staff Added", "phone_number": "9811111199"},
        )
        self.assertEqual(staff_p.status_code, 201)
        staff_pid = staff_p.get_json()["patient"]["id"]
        self.assertEqual(
            self.client.delete(f"/api/patients/{staff_pid}", headers=staff_headers).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/auth/admins", headers=staff_headers).status_code, 403)
        self.assertEqual(self.client.get("/api/auth/admins", headers=cm_headers).status_code, 403)

        # Campaign Manager: pending patient allowed, opt-in bypass blocked
        self.assertEqual(
            self.client.post(
                "/api/patients",
                headers=cm_headers,
                json={"full_name": "Blocked OptIn", "phone_number": "9811111111", "consent_status": "opted_in"},
            ).status_code,
            403,
        )
        p = self.client.post(
            "/api/patients",
            headers=cm_headers,
            json={"full_name": "Pending Patient", "phone_number": "9811111111"},
        )
        self.assertEqual(p.status_code, 201)
        pid = p.get_json()["patient"]["id"]

        self.assertEqual(
            self.client.patch(f"/api/patients/{pid}/consent", headers=staff_headers, json={"consent_status": "opted_out"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.patch(f"/api/patients/{pid}/consent", headers=staff_headers, json={"consent_status": "opted_in", "reason": "Patient signed desk form"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.patch(f"/api/patients/{pid}/consent", headers=cm_headers, json={"consent_status": "opted_out"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.patch(f"/api/patients/{pid}/consent", headers=cm_headers, json={"consent_status": "opted_in"}).status_code,
            403,
        )

        # Platform Admin CANNOT access hospital patient/template/campaign data
        self.assertEqual(self.client.get("/api/patients", headers=self.platform_headers).status_code, 403)

    def test_forgot_password_honest_and_non_enumerating(self):
        self.assertEqual(self.client.post("/api/auth/forgot-password", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/auth/forgot-password", json={"email": "bad"}).status_code, 400)

        # When neither SMTP nor local email preview is enabled (e.g. production without SMTP),
        # server must return 503 honestly and identically for existing/missing emails.
        prev = self.app.config.get("LOCAL_EMAIL_PREVIEW")
        self.app.config["LOCAL_EMAIL_PREVIEW"] = False
        try:
            r_exists = self.client.post("/api/auth/forgot-password", json={"email": "suite_admin@hospital.local"})
            r_missing = self.client.post("/api/auth/forgot-password", json={"email": "nobody@hospital.local"})
            self.assertEqual(r_exists.status_code, 503)
            self.assertEqual(r_missing.status_code, 503)
            self.assertEqual(r_exists.get_json(), r_missing.get_json())
        finally:
            if prev is None:
                self.app.config.pop("LOCAL_EMAIL_PREVIEW", None)
            else:
                self.app.config["LOCAL_EMAIL_PREVIEW"] = prev

    def test_password_change_revokes_all_sessions(self):
        login_a = self.client.post("/api/auth/login", json={"email": "suite_admin@hospital.local", "password": "Strong@Password1!"})
        login_b = self.client.post("/api/auth/login", json={"email": "suite_admin@hospital.local", "password": "Strong@Password1!"})
        headers_a = {"Authorization": f"Bearer {login_a.get_json()['access_token']}"}
        headers_b = {"Authorization": f"Bearer {login_b.get_json()['access_token']}"}

        ch = self.client.post(
            "/api/auth/change-password",
            headers=headers_a,
            json={"current_password": "Strong@Password1!", "new_password": "NewStrong@Password2!"},
        )
        self.assertEqual(ch.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me", headers=headers_a).status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me", headers=headers_b).status_code, 401)

    def test_patient_soft_delete_and_consent_preservation(self):
        p = self.client.post(
            "/api/patients",
            headers=self.headers,
            json={"full_name": "Soft Delete Me", "phone_number": "9822222222", "consent_status": "opted_in"},
        )
        pid = p.get_json()["patient"]["id"]
        self.assertEqual(self.client.delete(f"/api/patients/{pid}", headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get(f"/api/patients/{pid}", headers=self.headers).status_code, 404)

        with db_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM consent_audit_logs WHERE patient_id = %s", (pid,))
            self.assertGreaterEqual(cur.fetchone()["cnt"], 2)

        restored = self.client.post(f"/api/patients/{pid}/restore", headers=self.headers)
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(restored.get_json()["patient"]["consent_status"], "pending")

    def test_webhook_security_cancel_keyword_and_log_validation(self):
        p = self.client.post(
            "/api/patients",
            headers=self.headers,
            json={"full_name": "Cancel Test", "phone_number": "9833333333", "consent_status": "opted_in"},
        )
        pid = p.get_json()["patient"]["id"]

        raw = json.dumps({"entry": []}).encode("utf-8")
        self.assertEqual(self.client.post("/api/webhooks/whatsapp", data=raw, content_type="application/json").status_code, 403)
        self.assertEqual(
            self.client.post(
                "/api/webhooks/whatsapp",
                data=raw,
                content_type="application/json",
                headers={"X-Hub-Signature-256": "sha256=deadbeef"},
            ).status_code,
            403,
        )

        cancel_payload = json.dumps({
            "entry": [{"changes": [{"value": {"messages": [{"id": "wamid.CANCEL1", "from": "919833333333", "text": {"body": "cancel"}}]}}]}]
        }).encode("utf-8")
        self.assertEqual(
            self.client.post(
                "/api/webhooks/whatsapp",
                data=cancel_payload,
                content_type="application/json",
                headers={"X-Hub-Signature-256": _sign_body(cancel_payload)},
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get(f"/api/patients/{pid}", headers=self.headers).get_json()["patient"]["consent_status"], "opted_in")

        for txt, expected_status in [("STOP", "opted_out"), ("START", "opted_in")]:
            body = json.dumps({
                "entry": [{"changes": [{"value": {"messages": [{"id": f"wamid.{txt}", "from": "919833333333", "text": {"body": txt}}]}}]}]
            }).encode("utf-8")
            self.assertEqual(
                self.client.post(
                    "/api/webhooks/whatsapp",
                    data=body,
                    content_type="application/json",
                    headers={"X-Hub-Signature-256": _sign_body(body)},
                ).status_code,
                200,
            )
            self.assertEqual(self.client.get(f"/api/patients/{pid}", headers=self.headers).get_json()["patient"]["consent_status"], expected_status)

        with db_cursor() as cur:
            cur.execute("SELECT event_type FROM message_logs WHERE whatsapp_message_id = 'wamid.START'")
            self.assertEqual(cur.fetchone()["event_type"], "opt_in")

        self.assertEqual(self.client.get("/api/webhooks/logs?limit=abc", headers=self.headers).status_code, 400)
        self.assertEqual(self.client.get("/api/webhooks/logs?campaign_id=xyz", headers=self.headers).status_code, 400)
        self.assertEqual(self.client.get("/api/webhooks/logs?direction=invalid", headers=self.headers).status_code, 400)

    def test_campaign_approval_concurrent_dispatch_and_end_to_end_regression(self):
        p1 = self.client.post(
            "/api/patients",
            headers=self.headers,
            json={"full_name": "=Rohan Mehta", "phone_number": "9900112233", "department": "Cardiology", "consent_status": "opted_in"},
        )
        p1_id = p1.get_json()["patient"]["id"]

        csv_bytes = (
            b"full_name,phone_number,department,consent_status\n"
            b"Meera Iyer,+919900112244,Pediatrics,opted_out\n"
            b"Pending Pat,+919900112255,General,\n"
            b"Broken Row,123,General,opted_in\n"
        )
        csv_res = self.client.post(
            "/api/patients/import-csv",
            headers=self.headers,
            data={"file": (io.BytesIO(csv_bytes), "test.csv"), "duplicate_mode": "skip"},
            content_type="multipart/form-data",
        )
        self.assertEqual(csv_res.status_code, 200)
        self.assertEqual(csv_res.get_json()["summary"]["inserted"], 2)
        p2 = self.client.get("/api/patients?search=Meera", headers=self.headers).get_json()["patients"][0]

        tpl_res = self.client.post(
            "/api/templates",
            headers=self.headers,
            json={
                "name": "suite_header_body_msg",
                "category": "UTILITY",
                "header_text": "Alert: {{1}}",
                "body_text": "Hello {{1}}, reminder from {{2}}.",
                "approval_status": "APPROVED",
            },
        )
        tpl = tpl_res.get_json()["template"]

        camp_res = self.client.post(
            "/api/campaigns",
            headers=self.headers,
            json={
                "name": "Suite Cardiology Reminder",
                "template_id": tpl["id"],
                "patient_ids": [p1_id, p2["id"]],
                "scheduled_at": "2026-01-01T08:00:00Z",
                "template_variables": {"header": {"1": "{{patient.department}}"}, "body": {"1": "{{patient.full_name}}", "2": "{{patient.department}}"}},
            },
        )
        camp = camp_res.get_json()["campaign"]
        cid = camp["id"]
        self.assertEqual(camp["total_recipients"], 1)
        self.assertEqual(camp["skipped_opt_out_count"], 1)
        self.assertEqual(camp["status"], "draft")

        # Sending unapproved draft must fail (400)
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/send", headers=self.headers).status_code, 400)
        # Explicitly approve before sending
        app_res = self.client.post(f"/api/campaigns/{cid}/approve", headers=self.headers)
        self.assertEqual(app_res.status_code, 200)
        self.assertEqual(app_res.get_json()["campaign"]["status"], "scheduled")

        send_calls = []

        def _slow_mock_send(**kwargs):
            send_calls.append(kwargs)
            time.sleep(0.15)
            return {
                "success": True,
                "attempts": 1,
                "message_id": "wamid.SUITE_001",
                "error_code": None,
                "error_message": None,
                "response": {"messages": [{"id": "wamid.SUITE_001"}]},
                "payload": {},
            }

        dispatch_statuses = []

        def _send_thread():
            c = self.app.test_client()
            dispatch_statuses.append(c.post(f"/api/campaigns/{cid}/send", headers=self.headers).status_code)

        with patch("services.dispatch_queue_service.send_template_message", side_effect=_slow_mock_send):
            t1 = threading.Thread(target=_send_thread)
            t2 = threading.Thread(target=_send_thread)
            t1.start()
            t2.start()
            t1.join()
            t2.join()

        self.assertEqual(sorted(dispatch_statuses), [200, 409])
        self.assertEqual(len(send_calls), 1)
        self.assertEqual(send_calls[0]["header_parameters"], ["Cardiology"])

        wh_body = json.dumps({
            "entry": [{"changes": [{"value": {
                "statuses": [
                    {"id": "wamid.SUITE_001", "status": "delivered"},
                    {"id": "wamid.SUITE_001", "status": "read"},
                    {"id": "wamid.SUITE_001", "status": "failed"},
                ],
                "messages": [{"id": "wamid.INB_SUITE", "from": "919900112233", "text": {"body": "STOP"}}],
            }}]}]
        }).encode("utf-8")
        self.assertEqual(
            self.client.post(
                "/api/webhooks/whatsapp",
                data=wh_body,
                content_type="application/json",
                headers={"X-Hub-Signature-256": _sign_body(wh_body)},
            ).status_code,
            200,
        )

        camp_after = self.client.get(f"/api/campaigns/{cid}", headers=self.headers).get_json()["campaign"]
        self.assertEqual(camp_after["read_count"], 1)
        self.assertEqual(camp_after["failed_count"], 0)
        csv_export = self.client.get(f"/api/analytics/campaigns/{cid}/export", headers=self.headers)
        self.assertIn("'=Rohan Mehta", csv_export.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
