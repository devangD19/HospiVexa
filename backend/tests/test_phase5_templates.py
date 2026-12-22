"""Phase 5 tests: Hospital template CRUD, categories, buttons, duplicate/archive/restore,
central Platform Template Library, independent copying with source traceability,
cross-hospital isolation, RBAC, honest Meta submission/statuses, and campaign eligibility.
"""

import os
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from config.settings import Config
from database.db import db_cursor, reset_pools
from database.setup_test_db import TEST_DB_NAME, ensure_test_database

if TEST_DB_NAME == os.getenv("DB_NAME", "hospital_campaign"):
    raise RuntimeError("Refusing to run test suite against live database!")

Config.DB_NAME = TEST_DB_NAME
reset_pools()

from app import create_app
from services.rate_limiter import limiter


class Phase5TemplatesAndLibraryTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_test_database()
        cls.tmp_storage = tempfile.mkdtemp(prefix="hospivexa_phase5_tpl_")
        cls.app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "APP_ENV": "development",
                "SIMULATED_WHATSAPP_DISPATCH": False,
                "PRIVATE_STORAGE_DIR": cls.tmp_storage,
                "LOCAL_MAILBOX_DIR": os.path.join(cls.tmp_storage, "local_mailbox"),
                "LOCAL_EMAIL_PREVIEW": True,
                "SMTP_HOST": "",
                "SMTP_FROM_EMAIL": "",
            },
        )
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_storage, ignore_errors=True)

    def setUp(self):
        limiter.reset()
        self._truncate_all()
        p_res = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Platform Admin",
                "email": "platform@hospivexa.local",
                "password": "Strong@Password1!",
            },
        )
        self.assertEqual(p_res.status_code, 201)
        self.platform_headers = {"Authorization": f"Bearer {p_res.get_json()['access_token']}"}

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
                "platform_template_library",
                "patients",
                "admins",
                "hospitals",
            ):
                cur.execute(f"TRUNCATE TABLE `{table}`")
            cur.execute("SET FOREIGN_KEY_CHECKS = 1")

    def _setup_hospital(self, name, email, phone):
        captured = []

        def _fake_send(to_email, subject, body_text, **_kwargs):
            captured.append(body_text)
            return {"sent": True}

        with patch("services.hospital_service.send_email", side_effect=_fake_send):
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
        self.assertEqual(reg.status_code, 201)
        token = captured[0].split("token=")[1].splitlines()[0].strip()
        self.assertEqual(self.client.post("/api/auth/verify-email", json={"token": token}).status_code, 200)
        return reg.get_json()["hospital"]["id"], {"Authorization": f"Bearer {reg.get_json()['access_token']}"}

    def _create_member(self, admin_headers, email, role):
        res = self.client.post(
            "/api/auth/register",
            headers=admin_headers,
            json={
                "full_name": f"User {role}",
                "email": email,
                "password": "Strong@Password1!",
                "role": role,
            },
        )
        self.assertEqual(res.status_code, 201)
        return {"Authorization": f"Bearer {res.get_json()['access_token']}"}

    def test_hospital_template_crud_buttons_duplicate_archive_and_campaign_eligibility(self):
        _, h_a = self._setup_hospital("Tpl Hosp A", "tpla@hosp.local", "+919888800001")
        _, h_b = self._setup_hospital("Tpl Hosp B", "tplb@hosp.local", "+919888800002")
        staff_a = self._create_member(h_a, "staff.a@hosp.local", "staff")

        # Validation rejects non-sequential variables and bad buttons
        self.assertEqual(
            self.client.post(
                "/api/templates",
                headers=h_a,
                json={"name": "bad_vars", "body_text": "Hello {{2}}"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/templates",
                headers=h_a,
                json={
                    "name": "bad_btn",
                    "body_text": "Hello {{1}}",
                    "buttons": [{"type": "URL", "text": "Open", "url": "javascript:alert(1)"}],
                },
            ).status_code,
            400,
        )

        # Create valid template (defaults honestly to Local DRAFT)
        created = self.client.post(
            "/api/templates",
            headers=h_a,
            json={
                "name": "visit_reminder_v1",
                "category": "UTILITY",
                "use_case_category": "Appointment Reminders",
                "header_text": "Visit Reminder",
                "body_text": "Hello {{1}}, your visit for {{2}} is scheduled tomorrow.",
                "footer_text": "Reply STOP to opt out.",
                "buttons": [{"type": "QUICK_REPLY", "text": "Confirm Visit"}],
            },
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        tpl = created.get_json()["template"]
        self.assertEqual(tpl["approval_status"], "DRAFT")
        self.assertEqual(tpl["template_origin"], "local")
        self.assertEqual(tpl["use_case_category"], "Appointment Reminders")
        self.assertEqual(len(tpl["buttons"]), 1)

        # Duplicate creates independent DRAFT copy
        dup = self.client.post(f"/api/templates/{tpl['id']}/duplicate", headers=h_a)
        self.assertEqual(dup.status_code, 201)
        self.assertTrue(dup.get_json()["template"]["name"].endswith("_copy"))
        self.assertEqual(dup.get_json()["template"]["approval_status"], "DRAFT")

        # Cross-hospital isolation: Hospital B cannot see/edit/duplicate/archive Hospital A's template
        self.assertEqual(self.client.get(f"/api/templates/{tpl['id']}", headers=h_b).status_code, 404)
        self.assertEqual(self.client.put(f"/api/templates/{tpl['id']}", headers=h_b, json={"body_text": "x"}).status_code, 404)
        self.assertEqual(self.client.post(f"/api/templates/{tpl['id']}/duplicate", headers=h_b).status_code, 404)
        self.assertEqual(self.client.post(f"/api/templates/{tpl['id']}/archive", headers=h_b).status_code, 404)

        # Hospital Staff RBAC: cannot create, edit, duplicate, or archive templates
        self.assertEqual(self.client.post("/api/templates", headers=staff_a, json={"name": "s_tpl", "body_text": "hi"}).status_code, 403)
        self.assertEqual(self.client.put(f"/api/templates/{tpl['id']}", headers=staff_a, json={"body_text": "x"}).status_code, 403)
        self.assertEqual(self.client.post(f"/api/templates/{tpl['id']}/duplicate", headers=staff_a).status_code, 403)
        self.assertEqual(self.client.post(f"/api/templates/{tpl['id']}/archive", headers=staff_a).status_code, 403)

        # Campaign eligibility: DRAFT, PAUSED, DISABLED, REJECTED, and archived templates blocked
        for blocked_status in ("DRAFT", "REJECTED", "PAUSED", "DISABLED"):
            self.assertEqual(
                self.client.put(f"/api/templates/{tpl['id']}", headers=h_a, json={"approval_status": blocked_status}).status_code,
                200,
            )
            self.assertEqual(
                self.client.post(
                    "/api/campaigns",
                    headers=h_a,
                    json={"name": "Blocked Camp", "template_id": tpl["id"]},
                ).status_code,
                400,
            )

        # Archive hides template from default list and blocks campaign usage even if APPROVED
        self.client.put(f"/api/templates/{tpl['id']}", headers=h_a, json={"approval_status": "APPROVED"})
        self.assertEqual(self.client.post(f"/api/templates/{tpl['id']}/archive", headers=h_a).status_code, 200)
        self.assertEqual(
            self.client.post("/api/campaigns", headers=h_a, json={"name": "Archived", "template_id": tpl["id"]}).status_code,
            400,
        )
        default_list = self.client.get("/api/templates", headers=h_a).get_json()["templates"]
        self.assertFalse(any(t["id"] == tpl["id"] for t in default_list))
        self.assertEqual(self.client.post(f"/api/templates/{tpl['id']}/restore", headers=h_a).status_code, 200)

    def test_platform_template_library_publish_copy_independence_and_meta_submit(self):
        _, h_a = self._setup_hospital("Lib Hosp A", "liba@hosp.local", "+919899900001")
        cm_a = self._create_member(h_a, "cm.lib@hosp.local", "campaign_manager")
        staff_a = self._create_member(h_a, "staff.lib@hosp.local", "staff")

        # Hospital users CANNOT create or edit Platform Library templates
        self.assertEqual(
            self.client.post(
                "/api/platform/template-library",
                headers=h_a,
                json={"name": "hack_lib", "body_text": "nope"},
            ).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/template-library", headers=staff_a).status_code, 403)

        # Platform Admin creates an UNPUBLISHED shared template
        p_tpl = self.client.post(
            "/api/platform/template-library",
            headers=self.platform_headers,
            json={
                "name": "seasonal_flu_drive",
                "use_case_category": "Seasonal Campaigns",
                "meta_category": "MARKETING",
                "header_text": "Flu Drive",
                "body_text": "Hello {{1}}, join our {{2}} flu vaccination drive.",
                "footer_text": "Reply STOP to opt out.",
                "is_published": False,
            },
        )
        self.assertEqual(p_tpl.status_code, 201, p_tpl.get_json())
        lib_id = p_tpl.get_json()["template"]["id"]

        # Unpublished template is HIDDEN from hospitals and cannot be copied
        self.assertEqual(len(self.client.get("/api/template-library", headers=h_a).get_json()["templates"]), 0)
        self.assertEqual(self.client.post(f"/api/template-library/{lib_id}/copy", headers=h_a).status_code, 404)

        # Publish -> visible to Hospital Admin and Campaign Manager
        self.assertEqual(
            self.client.patch(
                f"/api/platform/template-library/{lib_id}/publish",
                headers=self.platform_headers,
                json={"is_published": True},
            ).status_code,
            200,
        )
        self.assertEqual(len(self.client.get("/api/template-library", headers=cm_a).get_json()["templates"]), 1)

        # Copy creates independent hospital-owned DRAFT copy with source traceability
        copied = self.client.post(f"/api/template-library/{lib_id}/copy", headers=cm_a)
        self.assertEqual(copied.status_code, 201, copied.get_json())
        c_tpl = copied.get_json()["template"]
        self.assertEqual(c_tpl["source_platform_template_id"], lib_id)
        self.assertEqual(c_tpl["template_origin"], "platform_copy")
        self.assertEqual(c_tpl["approval_status"], "DRAFT")

        # Customizing copy MUST NOT alter original platform template
        self.assertEqual(
            self.client.put(
                f"/api/templates/{c_tpl['id']}",
                headers=h_a,
                json={"body_text": "Customized for Hospital A: {{1}} {{2}}"},
            ).status_code,
            200,
        )
        orig_after = self.client.get("/api/platform/template-library", headers=self.platform_headers).get_json()["templates"]
        orig_row = next(t for t in orig_after if t["id"] == lib_id)
        self.assertNotIn("Customized for Hospital A", orig_row["body_text"])

        # Honest Meta submit: returns 400 when WhatsApp creds are NOT configured (never fakes approval)
        self.assertEqual(
            self.client.post(f"/api/templates/{c_tpl['id']}/submit-to-meta", headers=h_a).status_code,
            400,
        )

        # Configure WhatsApp creds and mock Meta Graph API response -> sets SUBMITTED + meta_template_id
        self.client.put(
            "/api/whatsapp/config",
            headers=h_a,
            json={
                "waba_id": "WABA_TEST_1",
                "phone_number_id": "PNID_TEST_1",
                "access_token": "tok_test_1",
                "app_secret": "sec_test_1",
                "webhook_verify_token": "ver_test_1",
            },
        )
        mock_resp = MagicMock(status_code=200, content=b'{"id":"meta_999","status":"PENDING"}')
        mock_resp.json.return_value = {"id": "meta_999", "status": "PENDING"}
        with patch("services.whatsapp_service.requests.post", return_value=mock_resp):
            sub = self.client.post(f"/api/templates/{c_tpl['id']}/submit-to-meta", headers=h_a)
        self.assertEqual(sub.status_code, 200, sub.get_json())
        self.assertEqual(sub.get_json()["template"]["meta_template_id"], "meta_999")
        self.assertEqual(sub.get_json()["template"]["approval_status"], "PENDING")


if __name__ == "__main__":
    unittest.main()
