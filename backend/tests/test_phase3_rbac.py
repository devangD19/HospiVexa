"""Phase 3 tests: Multi-tenant isolation, 4-role RBAC matrix, Hospital Staff patient & consent
permissions, staff management CRUD, role escalation prevention, and audit trail checks.
"""

import io
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from config.settings import Config
from database.db import db_cursor, reset_pools
from database.setup_test_db import TEST_DB_NAME, ensure_test_database

if TEST_DB_NAME == os.getenv("DB_NAME", "hospital_campaign"):
    raise RuntimeError("Refusing to run test suite against live database!")

Config.DB_NAME = TEST_DB_NAME
reset_pools()

from app import create_app
from services.rate_limiter import limiter


def _pdf():
    return b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"


class Phase3RBACAndIsolationTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_test_database()
        cls.tmp_storage = tempfile.mkdtemp(prefix="hospivexa_phase3_rbac_")
        cls.app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "APP_ENV": "development",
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
        self.assertEqual(reg.status_code, 201, reg.get_json())
        token = captured[0].split("token=")[1].splitlines()[0].strip()
        self.assertEqual(self.client.post("/api/auth/verify-email", json={"token": token}).status_code, 200)
        data = reg.get_json()
        return data["hospital"]["id"], {"Authorization": f"Bearer {data['access_token']}"}

    def _create_member(self, admin_headers, full_name, email, role, mobile=None):
        payload = {
            "full_name": full_name,
            "email": email,
            "password": "Strong@Password1!",
            "role": role,
        }
        if mobile:
            payload["mobile_number"] = mobile
        res = self.client.post("/api/auth/register", headers=admin_headers, json=payload)
        self.assertEqual(res.status_code, 201, res.get_json())
        return res.get_json()["admin"], {"Authorization": f"Bearer {res.get_json()['access_token']}"}

    def test_staff_permissions_and_escalation_guards(self):
        hid_a, admin_a = self._setup_hospital("Alpha Hosp", "admin.a@hosp.local", "+919844400001")
        cm_a, cm_headers = self._create_member(admin_a, "CM Alpha", "cm.a@hosp.local", "campaign_manager")
        staff_a, staff_headers = self._create_member(
            admin_a, "Staff Alpha", "staff.a@hosp.local", "staff", mobile="+919844400010"
        )
        self.assertEqual(staff_a["role_label"], "Hospital Staff")
        self.assertEqual(staff_a["hospital_id"], hid_a)

        # Staff can add, update, view, search patients & record consent + view consent history
        p_res = self.client.post(
            "/api/patients",
            headers=staff_headers,
            json={
                "full_name": "Rohan Kulkarni",
                "phone_number": "+919800011111",
                "department": "Cardiology",
                "consent_status": "opted_in",
                "hospital_id": 9999,  # spoofed ID MUST be ignored!
            },
        )
        self.assertEqual(p_res.status_code, 201, p_res.get_json())
        pid = p_res.get_json()["patient"]["id"]

        u_res = self.client.put(
            f"/api/patients/{pid}",
            headers=staff_headers,
            json={"department": "General Medicine", "notes": "Updated by desk staff"},
        )
        self.assertEqual(u_res.status_code, 200)
        self.assertEqual(u_res.get_json()["patient"]["department"], "General Medicine")

        # Staff updates consent with source + reason -> audited
        c_res = self.client.patch(
            f"/api/patients/{pid}/consent",
            headers=staff_headers,
            json={"consent_status": "opted_out", "reason": "Requested opt-out at desk", "source": "whatsapp_webhook"},
        )
        self.assertEqual(c_res.status_code, 200)
        history = c_res.get_json()["patient"]["consent_history"]
        self.assertGreaterEqual(len(history), 2)
        # Spoofed webhook source coerced to safe 'admin_ui'
        self.assertEqual(history[0]["source"], "admin_ui")
        self.assertEqual(history[0]["changed_by"], staff_a["id"])

        # Staff RESTRICTIONS: no delete/restore, no staff mgmt, no WhatsApp config, no campaigns/templates mutation
        self.assertEqual(self.client.delete(f"/api/patients/{pid}", headers=staff_headers).status_code, 403)
        self.assertEqual(self.client.post(f"/api/patients/{pid}/restore", headers=staff_headers).status_code, 403)
        self.assertEqual(self.client.get("/api/auth/admins", headers=staff_headers).status_code, 403)
        self.assertEqual(self.client.get("/api/whatsapp/config", headers=staff_headers).status_code, 403)
        self.assertEqual(self.client.put("/api/whatsapp/config", headers=staff_headers, json={}).status_code, 403)
        self.assertEqual(
            self.client.post("/api/templates", headers=staff_headers, json={"name": "bad_tpl", "body_text": "hi"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/api/campaigns", headers=staff_headers, json={"name": "bad", "template_id": 1}).status_code,
            403,
        )

        # Campaign Manager RESTRICTIONS: no staff mgmt, no WhatsApp config, no delete, no opt-in bypass
        self.assertEqual(self.client.get("/api/auth/admins", headers=cm_headers).status_code, 403)
        self.assertEqual(self.client.put("/api/whatsapp/config", headers=cm_headers, json={}).status_code, 403)
        self.assertEqual(self.client.delete(f"/api/patients/{pid}", headers=cm_headers).status_code, 403)
        self.assertEqual(
            self.client.patch(f"/api/patients/{pid}/consent", headers=cm_headers, json={"consent_status": "opted_in"}).status_code,
            403,
        )

        # Hospital Admin edits staff details (full_name + mobile_number)
        edit_res = self.client.patch(
            f"/api/auth/admins/{staff_a['id']}",
            headers=admin_a,
            json={"full_name": "Staff Alpha Updated", "mobile_number": "+919844400099"},
        )
        self.assertEqual(edit_res.status_code, 200)
        self.assertEqual(edit_res.get_json()["admin"]["full_name"], "Staff Alpha Updated")
        self.assertEqual(edit_res.get_json()["admin"]["mobile_number"], "+919844400099")

        # Audit logs recorded patient + staff actions with server-resolved hospital_id
        with db_cursor() as cur:
            cur.execute(
                "SELECT action, hospital_id FROM admin_audit_logs WHERE action IN ('patient.created', 'patient.updated', 'patient.consent_updated', 'admin.updated')"
            )
            rows = cur.fetchall()
        self.assertTrue(rows)
        self.assertTrue(all(r["hospital_id"] == hid_a for r in rows))

        # Hospital Admin cannot escalate anyone to admin or super_admin
        self.assertEqual(
            self.client.patch(f"/api/auth/admins/{staff_a['id']}", headers=admin_a, json={"role": "super_admin"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(f"/api/auth/admins/{staff_a['id']}", headers=admin_a, json={"role": "admin"}).status_code,
            403,
        )
        # Role change bumps token_version immediately -> old JWT returns 401
        self.assertEqual(
            self.client.patch(f"/api/auth/admins/{staff_a['id']}", headers=admin_a, json={"role": "campaign_manager"}).status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/patients", headers=staff_headers).status_code, 401)
        # Deactivating staff immediately blocks access with 403
        self.assertEqual(
            self.client.patch(f"/api/auth/admins/{staff_a['id']}", headers=admin_a, json={"is_active": False}).status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/patients", headers=staff_headers).status_code, 403)

    def test_cross_tenant_isolation_and_platform_admin_boundaries(self):
        hid_a, admin_a = self._setup_hospital("Tenant A", "a@tenant.local", "+919855500001")
        hid_b, admin_b = self._setup_hospital("Tenant B", "b@tenant.local", "+919855500002")
        staff_b, staff_b_headers = self._create_member(admin_b, "Staff B", "staff.b@tenant.local", "staff")

        # Hospital A creates patient, template, campaign, and private document
        p_a = self.client.post(
            "/api/patients",
            headers=admin_a,
            json={"full_name": "Alpha Only", "phone_number": "+919900010001", "consent_status": "opted_in"},
        ).get_json()["patient"]
        t_a = self.client.post(
            "/api/templates",
            headers=admin_a,
            json={"name": "alpha_tpl", "body_text": "Hello {{1}}", "approval_status": "APPROVED"},
        ).get_json()["template"]
        c_a = self.client.post(
            "/api/campaigns",
            headers=admin_a,
            json={"name": "Alpha Campaign", "template_id": t_a["id"]},
        ).get_json()["campaign"]
        doc_a = self.client.post(
            "/api/hospitals/documents",
            headers=admin_a,
            data={"document_type": "registration_certificate", "file": (io.BytesIO(_pdf()), "a.pdf")},
            content_type="multipart/form-data",
        ).get_json()["document"]

        # Hospital B Admin & Staff CANNOT read, update, delete, or download ANY of Hospital A's records
        for hdrs in (admin_b, staff_b_headers):
            self.assertEqual(self.client.get(f"/api/patients/{p_a['id']}", headers=hdrs).status_code, 404)
            self.assertEqual(self.client.put(f"/api/patients/{p_a['id']}", headers=hdrs, json={"full_name": "X"}).status_code, 404)
            self.assertEqual(self.client.get(f"/api/campaigns/{c_a['id']}", headers=hdrs).status_code, 404)
            self.assertEqual(self.client.get(f"/api/templates/{t_a['id']}", headers=hdrs).status_code, 404)

        self.assertEqual(self.client.delete(f"/api/patients/{p_a['id']}", headers=admin_b).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/campaigns/{c_a['id']}", headers=admin_b).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/templates/{t_a['id']}", headers=admin_b).status_code, 404)
        self.assertEqual(self.client.get(f"/api/hospitals/documents/{doc_a['id']}/download", headers=admin_b).status_code, 404)
        # Hospital A Admin cannot modify Hospital B's staff account
        self.assertEqual(
            self.client.patch(f"/api/auth/admins/{staff_b['id']}", headers=admin_a, json={"full_name": "Hijack"}).status_code,
            404,
        )

        # Platform Admin CANNOT access patient records, WhatsApp config, templates, or campaigns directly
        for path in ("/api/patients", "/api/templates", "/api/campaigns", "/api/whatsapp/config", "/api/analytics/overview"):
            self.assertEqual(self.client.get(path, headers=self.platform_headers).status_code, 403, path)


if __name__ == "__main__":
    unittest.main()
