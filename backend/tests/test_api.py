"""Isolated end-to-end API integration tests running strictly on hospital_campaign_test."""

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
        resp = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Suite SuperAdmin",
                "email": "suite_super@hospital.local",
                "password": "StrongPassword123!",
            },
        )
        self.assertEqual(resp.status_code, 201, resp.get_json())
        self.token = resp.get_json()["access_token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def _truncate_test_tables(self):
        assert Config.DB_NAME == TEST_DB_NAME
        with db_cursor(commit=True) as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS = 0")
            for table in (
                "admin_audit_logs",
                "revoked_tokens",
                "consent_audit_logs",
                "message_logs",
                "campaign_recipients",
                "campaigns",
                "whatsapp_templates",
                "patients",
                "admins",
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

        # Logout revokes current JWT immediately
        out = self.client.post("/api/auth/logout", headers=self.headers)
        self.assertEqual(out.status_code, 200)
        after = self.client.get("/api/auth/me", headers=self.headers)
        self.assertEqual(after.status_code, 401)

        # Rate limiting blocks excessive failed login attempts with 429 + Retry-After
        limiter.reset()
        statuses = []
        for _ in range(Config.LOGIN_RATE_LIMIT_MAX + 1):
            r = self.client.post(
                "/api/auth/login",
                json={"email": "suite_super@hospital.local", "password": "WrongPassword"},
            )
            statuses.append(r.status_code)
            if r.status_code == 429:
                self.assertIn("Retry-After", r.headers)
        self.assertEqual(statuses[-1], 429)

        # Confirm passwords are never written to admin_audit_logs
        with db_cursor() as cur:
            cur.execute("SELECT details_json FROM admin_audit_logs")
            rows = cur.fetchall()
            for row in rows:
                self.assertNotIn("WrongPassword", str(row["details_json"]))
                self.assertNotIn("StrongPassword123!", str(row["details_json"]))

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
        # Verify honest auth status flags
        status_data = self.client.get("/api/auth/status").get_json()
        self.assertTrue(status_data["initialized"])
        self.assertFalse(status_data["password_reset_available"])
        self.assertFalse(status_data["email_configured"])
        self.assertFalse(status_data["multi_hospital_isolation"])
        role_codes = {r["value"] for r in status_data["roles"]}
        self.assertEqual(role_codes, {"super_admin", "admin", "campaign_manager", "staff"})

        # Create one account for each remaining role & verify login + role_label
        admin_user, admin_headers = self._create_user("admin@hospital.local", "admin")
        cm_user, cm_headers = self._create_user("cm@hospital.local", "campaign_manager")
        staff_user, staff_headers = self._create_user("staff@hospital.local", "staff")

        for email, expected_role, expected_label in [
            ("suite_super@hospital.local", "super_admin", "Super Admin"),
            ("admin@hospital.local", "admin", "Hospital Admin"),
            ("cm@hospital.local", "campaign_manager", "Campaign Manager"),
            ("staff@hospital.local", "staff", "Viewer / Staff"),
        ]:
            login_res = self.client.post("/api/auth/login", json={"email": email, "password": "StrongPassword123!"})
            self.assertEqual(login_res.status_code, 200)
            self.assertEqual(login_res.get_json()["admin"]["role"], expected_role)
            self.assertEqual(login_res.get_json()["admin"]["role_label"], expected_label)

        # Hospital Admin may create campaign_manager/staff, NOT admin/super_admin
        self.assertEqual(
            self.client.post(
                "/api/auth/register",
                headers=admin_headers,
                json={"full_name": "Bad Esc", "email": "esc@hospital.local", "password": "StrongPassword123!", "role": "admin"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/auth/register",
                headers=admin_headers,
                json={"full_name": "OK Staff", "email": "okstaff@hospital.local", "password": "StrongPassword123!", "role": "staff"},
            ).status_code,
            201,
        )
        # Hospital Admin cannot deactivate a super_admin or promote staff to admin
        super_id = self.client.get("/api/auth/me", headers=self.headers).get_json()["admin"]["id"]
        self.assertEqual(
            self.client.patch(f"/api/auth/admins/{super_id}", headers=admin_headers, json={"is_active": False}).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(f"/api/auth/admins/{staff_user['id']}", headers=admin_headers, json={"role": "admin"}).status_code,
            403,
        )
        # Hospital Admin CAN switch staff <-> campaign_manager
        self.assertEqual(
            self.client.patch(f"/api/auth/admins/{staff_user['id']}", headers=admin_headers, json={"role": "campaign_manager"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.patch(f"/api/auth/admins/{staff_user['id']}", headers=admin_headers, json={"role": "staff"}).status_code,
            200,
        )

        # Re-login staff after role toggle (token_version bumped!)
        self.assertEqual(self.client.get("/api/auth/me", headers=staff_headers).status_code, 401)
        staff_login = self.client.post("/api/auth/login", json={"email": "staff@hospital.local", "password": "StrongPassword123!"})
        staff_headers = {"Authorization": f"Bearer {staff_login.get_json()['access_token']}"}

        # Viewer / Staff: read allowed, create/edit/delete/dispatch blocked
        self.assertEqual(self.client.get("/api/patients", headers=staff_headers).status_code, 200)
        self.assertEqual(self.client.get("/api/templates", headers=staff_headers).status_code, 200)
        self.assertEqual(self.client.get("/api/campaigns", headers=staff_headers).status_code, 200)
        self.assertEqual(self.client.get("/api/analytics/overview", headers=staff_headers).status_code, 200)
        self.assertEqual(
            self.client.post(
                "/api/patients",
                headers=staff_headers,
                json={"full_name": "Blocked Staff Create", "phone_number": "9811111111"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/templates",
                headers=staff_headers,
                json={"name": "staff_tpl_blocked", "body_text": "Hi"},
            ).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/auth/admins", headers=staff_headers).status_code, 403)
        self.assertEqual(self.client.get("/api/auth/admins", headers=cm_headers).status_code, 403)

        # Campaign Manager: CAN create pending patient, cannot opt-in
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
        self.assertEqual(p.get_json()["patient"]["consent_status"], "pending")
        pid = p.get_json()["patient"]["id"]

        # Both staff and campaign_manager can mark opted_out safely, neither can opt_in
        self.assertEqual(
            self.client.patch(
                f"/api/patients/{pid}/consent",
                headers=staff_headers,
                json={"consent_status": "opted_out", "reason": "Requested over phone"},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.patch(
                f"/api/patients/{pid}/consent",
                headers=staff_headers,
                json={"consent_status": "opted_in"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                f"/api/patients/{pid}/consent",
                headers=cm_headers,
                json={"consent_status": "opted_in"},
            ).status_code,
            403,
        )
        # Hospital Admin CAN opt in
        self.assertEqual(
            self.client.patch(
                f"/api/patients/{pid}/consent",
                headers=admin_headers,
                json={"consent_status": "opted_in"},
            ).status_code,
            200,
        )

        # Campaign Manager: CAN draft template (not approve), create/cancel campaign, cannot delete or sync Meta
        self.assertEqual(
            self.client.post(
                "/api/templates",
                headers=cm_headers,
                json={"name": "cm_approved_attempt", "body_text": "Hi {{1}}", "approval_status": "APPROVED"},
            ).status_code,
            403,
        )
        cm_draft_tpl = self.client.post(
            "/api/templates",
            headers=cm_headers,
            json={"name": "cm_draft_tpl", "body_text": "Hi {{1}}"},
        )
        self.assertEqual(cm_draft_tpl.status_code, 201)
        self.assertEqual(self.client.post("/api/whatsapp/sync-templates", headers=cm_headers).status_code, 403)
        self.assertEqual(self.client.delete(f"/api/patients/{pid}", headers=cm_headers).status_code, 403)

        tpl = self.client.post(
            "/api/templates",
            headers=admin_headers,
            json={"name": "rbac_tpl", "body_text": "Hi {{1}}", "approval_status": "APPROVED"},
        )
        self.assertEqual(tpl.status_code, 201)
        tpl_id = tpl.get_json()["template"]["id"]

        # Staff cannot create campaigns
        self.assertEqual(
            self.client.post(
                "/api/campaigns",
                headers=staff_headers,
                json={"name": "Staff Blocked", "template_id": tpl_id, "patient_ids": [pid]},
            ).status_code,
            403,
        )
        # Campaign Manager CAN create & cancel, CANNOT delete
        camp = self.client.post(
            "/api/campaigns",
            headers=cm_headers,
            json={"name": "CM Campaign", "template_id": tpl_id, "patient_ids": [pid]},
        )
        self.assertEqual(camp.status_code, 201)
        cid = camp.get_json()["campaign"]["id"]
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/send", headers=staff_headers).status_code, 403)
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/cancel", headers=staff_headers).status_code, 403)
        self.assertEqual(self.client.post("/api/campaigns/run-scheduled", headers=staff_headers).status_code, 403)
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/cancel", headers=cm_headers).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/campaigns/{cid}", headers=cm_headers).status_code, 403)

        # super_admin can deactivate staff; admin cannot deactivate self
        self.assertEqual(
            self.client.patch(
                f"/api/auth/admins/{staff_user['id']}",
                headers=self.headers,
                json={"is_active": False},
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/auth/me", headers=staff_headers).status_code, 403)
        self.assertEqual(
            self.client.patch(
                f"/api/auth/admins/{admin_user['id']}",
                headers=admin_headers,
                json={"is_active": False},
            ).status_code,
            403,
        )

    def test_forgot_password_honest_and_non_enumerating(self):
        # Missing/invalid email -> 400
        self.assertEqual(self.client.post("/api/auth/forgot-password", json={}).status_code, 400)
        self.assertEqual(self.client.post("/api/auth/forgot-password", json={"email": "not-an-email"}).status_code, 400)

        # Existing and non-existing email return identical 503 response (no user enumeration, no fake send)
        r_exists = self.client.post("/api/auth/forgot-password", json={"email": "suite_super@hospital.local"})
        r_missing = self.client.post("/api/auth/forgot-password", json={"email": "nobody@hospital.local"})
        self.assertEqual(r_exists.status_code, 503)
        self.assertEqual(r_missing.status_code, 503)
        self.assertEqual(r_exists.get_json(), r_missing.get_json())
        self.assertIn("not configured", r_exists.get_json()["error"].lower())

    def test_password_change_revokes_all_sessions(self):
        # Issue two independent sessions for the same user
        login_a = self.client.post(
            "/api/auth/login",
            json={"email": "suite_super@hospital.local", "password": "StrongPassword123!"},
        )
        login_b = self.client.post(
            "/api/auth/login",
            json={"email": "suite_super@hospital.local", "password": "StrongPassword123!"},
        )
        headers_a = {"Authorization": f"Bearer {login_a.get_json()['access_token']}"}
        headers_b = {"Authorization": f"Bearer {login_b.get_json()['access_token']}"}
        self.assertEqual(self.client.get("/api/auth/me", headers=headers_a).status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me", headers=headers_b).status_code, 200)

        ch = self.client.post(
            "/api/auth/change-password",
            headers=headers_a,
            json={"current_password": "StrongPassword123!", "new_password": "NewStrongPassword456!"},
        )
        self.assertEqual(ch.status_code, 200)
        self.assertTrue(ch.get_json()["sessions_revoked"])

        # BOTH sessions MUST be invalidated immediately
        self.assertEqual(self.client.get("/api/auth/me", headers=headers_a).status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me", headers=headers_b).status_code, 401)

        # Old password fails, new password works
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"email": "suite_super@hospital.local", "password": "StrongPassword123!"},
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"email": "suite_super@hospital.local", "password": "NewStrongPassword456!"},
            ).status_code,
            200,
        )

    def test_patient_soft_delete_and_consent_preservation(self):
        p = self.client.post(
            "/api/patients",
            headers=self.headers,
            json={"full_name": "Soft Delete Me", "phone_number": "9822222222", "consent_status": "opted_in"},
        )
        self.assertEqual(p.status_code, 201)
        pid = p.get_json()["patient"]["id"]

        d = self.client.delete(f"/api/patients/{pid}", headers=self.headers)
        self.assertEqual(d.status_code, 200)

        # Hidden from normal reads
        self.assertEqual(self.client.get(f"/api/patients/{pid}", headers=self.headers).status_code, 404)
        self.assertEqual(self.client.get("/api/patients", headers=self.headers).get_json()["pagination"]["total"], 0)

        # Consent audit trail preserved in DB!
        with db_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM consent_audit_logs WHERE patient_id = %s", (pid,))
            self.assertGreaterEqual(cur.fetchone()["cnt"], 2)

        # Restore sets consent safely back to 'pending'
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

        # Unsigned and wrongly signed webhooks MUST be rejected with 403
        raw = json.dumps({"entry": []}).encode("utf-8")
        self.assertEqual(
            self.client.post("/api/webhooks/whatsapp", data=raw, content_type="application/json").status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/webhooks/whatsapp",
                data=raw,
                content_type="application/json",
                headers={"X-Hub-Signature-256": "sha256=deadbeef"},
            ).status_code,
            403,
        )

        # Signed "cancel" must NOT opt patient out
        cancel_payload = json.dumps({
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{"id": "wamid.CANCEL1", "from": "919833333333", "text": {"body": "cancel"}}]
                    }
                }]
            }]
        }).encode("utf-8")
        r_cancel = self.client.post(
            "/api/webhooks/whatsapp",
            data=cancel_payload,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign_body(cancel_payload)},
        )
        self.assertEqual(r_cancel.status_code, 200)
        self.assertEqual(
            self.client.get(f"/api/patients/{pid}", headers=self.headers).get_json()["patient"]["consent_status"],
            "opted_in",
        )

        # Signed "STOP" opts out, "START" opts in and logs event_type='opt_in'
        for txt, expected_status in [("STOP", "opted_out"), ("START", "opted_in")]:
            body = json.dumps({
                "entry": [{
                    "changes": [{
                        "value": {
                            "messages": [{"id": f"wamid.{txt}", "from": "919833333333", "text": {"body": txt}}]
                        }
                    }]
                }]
            }).encode("utf-8")
            res = self.client.post(
                "/api/webhooks/whatsapp",
                data=body,
                content_type="application/json",
                headers={"X-Hub-Signature-256": _sign_body(body)},
            )
            self.assertEqual(res.status_code, 200)
            self.assertEqual(
                self.client.get(f"/api/patients/{pid}", headers=self.headers).get_json()["patient"]["consent_status"],
                expected_status,
            )

        with db_cursor() as cur:
            cur.execute("SELECT event_type FROM message_logs WHERE whatsapp_message_id = 'wamid.START'")
            self.assertEqual(cur.fetchone()["event_type"], "opt_in")

        # Invalid query parameters return 400 (never 500)
        self.assertEqual(self.client.get("/api/webhooks/logs?limit=abc", headers=self.headers).status_code, 400)
        self.assertEqual(self.client.get("/api/webhooks/logs?campaign_id=xyz", headers=self.headers).status_code, 400)
        self.assertEqual(self.client.get("/api/webhooks/logs?direction=invalid", headers=self.headers).status_code, 400)

    def test_campaign_approval_concurrent_dispatch_and_end_to_end_regression(self):
        # 1. Create opted-in patient + CSV with default pending + opted_out + invalid phone
        p1 = self.client.post(
            "/api/patients",
            headers=self.headers,
            json={
                "full_name": "=Rohan Mehta",
                "phone_number": "9900112233",
                "department": "Cardiology",
                "consent_status": "opted_in",
            },
        )
        self.assertEqual(p1.status_code, 201)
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
        summary = csv_res.get_json()["summary"]
        self.assertEqual(summary["inserted"], 2)
        self.assertEqual(summary["failed_count"], 1)

        plist = self.client.get("/api/patients?search=Pending", headers=self.headers).get_json()["patients"]
        self.assertEqual(plist[0]["consent_status"], "pending")
        p2 = self.client.get("/api/patients?search=Meera", headers=self.headers).get_json()["patients"][0]

        # 2. DRAFT template cannot be used for campaign
        draft_tpl = self.client.post(
            "/api/templates",
            headers=self.headers,
            json={"name": "draft_tpl", "body_text": "Hello {{1}}"},
        )
        self.assertEqual(draft_tpl.status_code, 201)
        self.assertEqual(draft_tpl.get_json()["template"]["approval_status"], "DRAFT")
        blocked_camp = self.client.post(
            "/api/campaigns",
            headers=self.headers,
            json={
                "name": "Should Fail Draft",
                "template_id": draft_tpl.get_json()["template"]["id"],
                "patient_ids": [p1_id],
            },
        )
        self.assertEqual(blocked_camp.status_code, 400)

        # 3. Approved template with header + body variables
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
        self.assertEqual(tpl_res.status_code, 201)
        tpl = tpl_res.get_json()["template"]
        self.assertEqual(tpl["header_variable_count"], 1)
        self.assertEqual(tpl["body_variable_count"], 2)

        camp_res = self.client.post(
            "/api/campaigns",
            headers=self.headers,
            json={
                "name": "Suite Cardiology Reminder",
                "template_id": tpl["id"],
                "patient_ids": [p1_id, p2["id"]],
                "scheduled_at": "2026-01-01T08:00:00Z",
                "template_variables": {
                    "header": {"1": "{{patient.department}}"},
                    "body": {"1": "{{patient.full_name}}", "2": "{{patient.department}}"},
                },
            },
        )
        self.assertEqual(camp_res.status_code, 201)
        camp = camp_res.get_json()["campaign"]
        cid = camp["id"]
        self.assertEqual(camp["total_recipients"], 1)
        self.assertEqual(camp["skipped_opt_out_count"], 1)

        # 4. Concurrent double-dispatch must send EXACTLY ONCE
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
            r = c.post(f"/api/campaigns/{cid}/send", headers=self.headers)
            dispatch_statuses.append(r.status_code)

        with patch("services.campaign_service.send_template_message", side_effect=_slow_mock_send):
            t1 = threading.Thread(target=_send_thread)
            t2 = threading.Thread(target=_send_thread)
            t1.start()
            t2.start()
            t1.join()
            t2.join()

        self.assertEqual(sorted(dispatch_statuses), [200, 409])
        self.assertEqual(len(send_calls), 1)
        self.assertEqual(send_calls[0]["header_parameters"], ["Cardiology"])
        self.assertEqual(send_calls[0]["body_parameters"], ["=Rohan Mehta", "Cardiology"])

        # 5. Signed webhook: delivered -> read -> late failed (must stay read!) + STOP opt-out
        wh_body = json.dumps({
            "entry": [{
                "changes": [{
                    "value": {
                        "statuses": [
                            {"id": "wamid.SUITE_001", "status": "delivered"},
                            {"id": "wamid.SUITE_001", "status": "read"},
                            {"id": "wamid.SUITE_001", "status": "failed"},
                        ],
                        "messages": [
                            {"id": "wamid.INB_SUITE", "from": "919900112233", "text": {"body": "STOP"}},
                        ],
                    }
                }]
            }]
        }).encode("utf-8")
        wh_res = self.client.post(
            "/api/webhooks/whatsapp",
            data=wh_body,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign_body(wh_body)},
        )
        self.assertEqual(wh_res.status_code, 200)

        # Late failed MUST NOT downgrade read
        camp_after = self.client.get(f"/api/campaigns/{cid}", headers=self.headers).get_json()["campaign"]
        self.assertEqual(camp_after["read_count"], 1)
        self.assertEqual(camp_after["failed_count"], 0)

        # Patient opted out
        p1_after = self.client.get(f"/api/patients/{p1_id}", headers=self.headers).get_json()["patient"]
        self.assertEqual(p1_after["consent_status"], "opted_out")

        # 6. Analytics and formula-safe CSV export
        ov = self.client.get("/api/analytics/overview", headers=self.headers)
        self.assertEqual(ov.status_code, 200)
        self.assertEqual(ov.get_json()["totals"]["total_read"], 1)

        csv_export = self.client.get(f"/api/analytics/campaigns/{cid}/export", headers=self.headers)
        self.assertEqual(csv_export.status_code, 200)
        csv_text = csv_export.get_data(as_text=True)
        self.assertIn("wamid.SUITE_001", csv_text)
        self.assertIn("'=Rohan Mehta", csv_text)


if __name__ == "__main__":
    unittest.main()
