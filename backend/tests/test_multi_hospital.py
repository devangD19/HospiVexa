"""Multi-hospital onboarding, verification, document security, legal, and tenant isolation tests."""

import io
import os
from pathlib import Path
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


def _valid_pdf_bytes():
    return b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"


def _valid_png_bytes():
    return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"


class MultiHospitalTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_test_database()
        cls.tmp_storage = tempfile.mkdtemp(prefix="hospivexa_test_docs_")
        cls.app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "PRIVATE_STORAGE_DIR": cls.tmp_storage,
                "SMTP_HOST": "",
                "SMTP_FROM_EMAIL": "",
                "CAMPAIGN_DISPATCH_RATE_DELAY_SECONDS": 0.0,
            },
        )
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_storage, ignore_errors=True)

    def setUp(self):
        limiter.reset()
        self._truncate_all()

        # Bootstrap Platform Admin (super_admin, hospital_id = NULL)
        p_res = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Platform Admin",
                "email": "platform@hospivexa.local",
                "password": "StrongPassword123!",
            },
        )
        self.assertEqual(p_res.status_code, 201, p_res.get_json())
        self.platform_headers = {"Authorization": f"Bearer {p_res.get_json()['access_token']}"}

    def _truncate_all(self):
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

    def _register_and_verify_hospital(self, name, email, phone):
        captured_emails = []

        def _fake_send(to_email, subject, body_text, **_kwargs):
            captured_emails.append({"to": to_email, "subject": subject, "body": body_text})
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
        data = reg.get_json()
        self.assertEqual(data["hospital"]["verification_status"], "pending")
        self.assertFalse(data["admin"]["email_verified"])
        self.assertTrue(data["email_sent"])
        token = data["access_token"]
        hid = data["hospital"]["id"]

        # Extract verification token from captured email link
        body = captured_emails[0]["body"]
        raw_verify_token = body.split("token=")[1].splitlines()[0].strip()

        # Verify email (single-use)
        v1 = self.client.post("/api/auth/verify-email", json={"token": raw_verify_token})
        self.assertEqual(v1.status_code, 200)
        # Re-using the same token must FAIL
        v2 = self.client.post("/api/auth/verify-email", json={"token": raw_verify_token})
        self.assertEqual(v2.status_code, 400)

        headers = {"Authorization": f"Bearer {token}"}
        # Still blocked from workspace until Platform Admin verifies!
        self.assertEqual(self.client.get("/api/patients", headers=headers).status_code, 403)

        # Approve via Platform Admin
        approve = self.client.patch(
            f"/api/platform/hospitals/{hid}/status",
            headers=self.platform_headers,
            json={"status": "verified", "review_notes": "Checked in test"},
        )
        self.assertEqual(approve.status_code, 200)
        return hid, headers

    def test_full_onboarding_documents_verification_and_tenant_isolation(self):
        # 1. Public legal docs exist and are marked draft
        legal_res = self.client.get("/api/legal/documents")
        self.assertEqual(legal_res.status_code, 200)
        docs = legal_res.get_json()["documents"]
        self.assertEqual(len(docs), 3)
        self.assertTrue(all(d["is_draft"] for d in docs))

        # 2. Register Hospital A without accepting legal policies -> 400
        self.assertEqual(
            self.client.post(
                "/api/hospitals/register",
                json={
                    "hospital_name": "Bad Hosp",
                    "full_name": "No Terms",
                    "email": "bad@hosp.local",
                    "mobile_number": "9810000001",
                    "password": "Strong@Password1!",
                    "confirm_password": "Strong@Password1!",
                    "accepted_terms": False,
                    "accepted_privacy": True,
                },
            ).status_code,
            400,
        )

        # 3. Register Hospital A (SMTP unconfigured honestly reports email_sent: false)
        reg_a = self.client.post(
            "/api/hospitals/register",
            json={
                "hospital_name": "Hospital Alpha",
                "full_name": "Dr. Alpha",
                "email": "alpha@hosp.local",
                "mobile_number": "9810000001",
                "password": "Strong@Password1!",
                "confirm_password": "Strong@Password1!",
                "accepted_terms": True,
                "accepted_privacy": True,
            },
        )
        self.assertEqual(reg_a.status_code, 201, reg_a.get_json())
        self.assertFalse(reg_a.get_json()["email_sent"])
        self.assertEqual(reg_a.get_json()["hospital"]["verification_status"], "pending")
        hid_a = reg_a.get_json()["hospital"]["id"]
        headers_a = {"Authorization": f"Bearer {reg_a.get_json()['access_token']}"}

        # Duplicate hospital registration rejected (409)
        dup = self.client.post(
            "/api/hospitals/register",
            json={
                "hospital_name": "Hospital Alpha Dup",
                "full_name": "Dr. Alpha",
                "email": "alpha@hosp.local",
                "mobile_number": "9810000009",
                "password": "Strong@Password1!",
                "confirm_password": "Strong@Password1!",
                "accepted_terms": True,
                "accepted_privacy": True,
            },
        )
        self.assertEqual(dup.status_code, 409)

        # Legal acceptances recorded with version
        acc = self.client.get("/api/legal/acceptances", headers=headers_a).get_json()["acceptances"]
        self.assertEqual({a["document_type"] for a in acc}, {"terms_of_service", "privacy_policy"})

        # Pending unverified Hospital A CANNOT access patients
        self.assertEqual(self.client.get("/api/patients", headers=headers_a).status_code, 403)

        # Submit profile Sections A-D
        prof = self.client.put(
            "/api/hospitals/profile",
            headers=headers_a,
            json={
                "official_name": "Hospital Alpha",
                "hospital_type": "Multispeciality",
                "year_established": 2012,
                "legal_entity_name": "Alpha Healthcare Pvt Ltd",
                "entity_type": "Private Limited",
                "registration_number": "MH-2012-001",
                "registration_authority": "State Health Dept",
                "registered_address": "12 MG Road",
                "city": "Pune",
                "state": "Maharashtra",
                "pin_code": "411001",
                "representative_name": "Dr. Alpha",
                "representative_designation": "Director",
                "representative_authorized": True,
                "submit_for_review": True,
            },
        )
        self.assertEqual(prof.status_code, 200, prof.get_json())
        self.assertEqual(prof.get_json()["hospital"]["verification_status"], "pending")

        # Fake PDF (wrong magic bytes) rejected!
        bad_doc = self.client.post(
            "/api/hospitals/documents",
            headers=headers_a,
            data={"document_type": "registration_certificate", "file": (io.BytesIO(b"not a pdf"), "fake.pdf")},
            content_type="multipart/form-data",
        )
        self.assertEqual(bad_doc.status_code, 400)

        # Valid PDF + PNG accepted and stored privately
        good_pdf = self.client.post(
            "/api/hospitals/documents",
            headers=headers_a,
            data={"document_type": "registration_certificate", "file": (io.BytesIO(_valid_pdf_bytes()), "reg.pdf")},
            content_type="multipart/form-data",
        )
        self.assertEqual(good_pdf.status_code, 201, good_pdf.get_json())
        doc_a_id = good_pdf.get_json()["document"]["id"]
        # Uploading doc does NOT auto-verify!
        self.assertEqual(
            self.client.get("/api/hospitals/me", headers=headers_a).get_json()["hospital"]["verification_status"],
            "pending",
        )

        # Platform Admin CANNOT access patient records directly (403)
        self.assertEqual(self.client.get("/api/patients", headers=self.platform_headers).status_code, 403)
        self.assertEqual(self.client.get("/api/campaigns", headers=self.platform_headers).status_code, 403)

        # Platform Admin can download Hospital A's document & verify/reject
        dl_plat = self.client.get(
            f"/api/platform/hospitals/{hid_a}/documents/{doc_a_id}/download",
            headers=self.platform_headers,
        )
        self.assertEqual(dl_plat.status_code, 200)
        self.assertEqual(dl_plat.headers.get("X-Content-Type-Options"), "nosniff")
        dl_plat.close()

        # Reject requires a reason (400 without reason)
        self.assertEqual(
            self.client.patch(
                f"/api/platform/hospitals/{hid_a}/status",
                headers=self.platform_headers,
                json={"status": "rejected"},
            ).status_code,
            400,
        )
        # Mark additional_info_required then verified
        self.assertEqual(
            self.client.patch(
                f"/api/platform/hospitals/{hid_a}/status",
                headers=self.platform_headers,
                json={"status": "additional_info_required", "reason": "Need clearer seal"},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.patch(
                f"/api/platform/hospitals/{hid_a}/status",
                headers=self.platform_headers,
                json={"status": "verified"},
            ).status_code,
            200,
        )
        # Manually verify email on Hospital A via token for workspace test
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE admins SET email_verified = TRUE WHERE email = 'alpha@hosp.local'")

        # 4. Register + verify Hospital B cleanly via mocked email
        hid_b, headers_b = self._register_and_verify_hospital("Hospital Beta", "beta@hosp.local", "9820000002")
        self.assertNotEqual(hid_a, hid_b)

        # Hospital B CANNOT download Hospital A's document (404)
        self.assertEqual(
            self.client.get(f"/api/hospitals/documents/{doc_a_id}/download", headers=headers_b).status_code,
            404,
        )

        # 5. Cross-hospital tenant isolation: same phone number allowed independently in A & B!
        p_a = self.client.post(
            "/api/patients",
            headers=headers_a,
            json={"full_name": "Alpha Patient", "phone_number": "9999900001", "consent_status": "opted_in"},
        )
        p_b = self.client.post(
            "/api/patients",
            headers=headers_b,
            json={"full_name": "Beta Patient", "phone_number": "9999900001", "consent_status": "opted_in"},
        )
        self.assertEqual(p_a.status_code, 201)
        self.assertEqual(p_b.status_code, 201)
        pid_a = p_a.get_json()["patient"]["id"]

        # Hospital B CANNOT read, edit, archive, or see Hospital A's patient
        self.assertEqual(self.client.get(f"/api/patients/{pid_a}", headers=headers_b).status_code, 404)
        self.assertEqual(
            self.client.put(f"/api/patients/{pid_a}", headers=headers_b, json={"full_name": "Hacked"}).status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/api/patients/{pid_a}", headers=headers_b).status_code, 404)
        list_b = self.client.get("/api/patients", headers=headers_b).get_json()["patients"]
        self.assertEqual(len(list_b), 1)
        self.assertEqual(list_b[0]["full_name"], "Beta Patient")

        # Same template isolation
        t_a = self.client.post(
            "/api/templates",
            headers=headers_a,
            json={"name": "shared_name", "body_text": "Alpha {{1}}", "approval_status": "APPROVED"},
        )
        t_b = self.client.post(
            "/api/templates",
            headers=headers_b,
            json={"name": "shared_name", "body_text": "Beta {{1}}", "approval_status": "APPROVED"},
        )
        self.assertEqual(t_a.status_code, 201)
        self.assertEqual(t_b.status_code, 201)
        # Hospital B cannot create campaign using Hospital A's template_id
        self.assertEqual(
            self.client.post(
                "/api/campaigns",
                headers=headers_b,
                json={"name": "Cross Tenant", "template_id": t_a.get_json()["template"]["id"]},
            ).status_code,
            404,
        )

        # Suspend Hospital A -> immediately blocks workspace access
        self.assertEqual(
            self.client.patch(
                f"/api/platform/hospitals/{hid_a}/status",
                headers=self.platform_headers,
                json={"status": "suspended", "reason": "Policy review"},
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/patients", headers=headers_a).status_code, 403)

    def test_password_reset_token_single_use_and_revokes_sessions(self):
        _, headers_b = self._register_and_verify_hospital("Reset Hosp", "reset@hosp.local", "9830000003")
        captured = []

        def _fake_send(to_email, subject, body_text, **_kwargs):
            captured.append(body_text)
            return {"sent": True}

        with patch("routes.auth_routes.is_email_configured", return_value=True), patch(
            "routes.auth_routes.send_email", side_effect=_fake_send
        ):
            r1 = self.client.post("/api/auth/forgot-password", json={"email": "reset@hosp.local"})
            r2 = self.client.post("/api/auth/forgot-password", json={"email": "nobody@hosp.local"})
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r1.get_json(), r2.get_json())

        raw_reset_token = captured[0].split("token=")[1].splitlines()[0].strip()
        res_ok = self.client.post(
            "/api/auth/reset-password",
            json={"token": raw_reset_token, "new_password": "BrandNew@Password2!"},
        )
        self.assertEqual(res_ok.status_code, 200)

        # Replay of single-use token must fail
        res_replay = self.client.post(
            "/api/auth/reset-password",
            json={"token": raw_reset_token, "new_password": "Another@Password3!"},
        )
        self.assertEqual(res_replay.status_code, 400)

        # Old JWT session is immediately revoked!
        self.assertEqual(self.client.get("/api/auth/me", headers=headers_b).status_code, 401)
        # New password logs in cleanly
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"email": "reset@hosp.local", "password": "BrandNew@Password2!"},
            ).status_code,
            200,
        )


if __name__ == "__main__":
    unittest.main()
