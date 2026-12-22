"""Phase 2 tests: Hospital profile management, private document upload/replace/download,
5-step onboarding checklist, automatic self-service activation, legacy pending handling,
suspension enforcement, and tenant isolation.
"""

import io
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from config.settings import Config
from database.db import db_cursor, reset_pools
from database.migrations import __path__ as _mig_path
from database.setup_test_db import TEST_DB_NAME, ensure_test_database

if TEST_DB_NAME == os.getenv("DB_NAME", "hospital_campaign"):
    raise RuntimeError("Refusing to run test suite against live database!")

Config.DB_NAME = TEST_DB_NAME
reset_pools()

from app import create_app
from database.migrate import _load_python_migration
from pathlib import Path
from services.rate_limiter import limiter


def _pdf(label=b"v1"):
    return b"%PDF-1.4\n% " + label + b"\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"


def _png():
    return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"


class Phase2OnboardingTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_test_database()
        cls.tmp_storage = tempfile.mkdtemp(prefix="hospivexa_phase2_")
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

    def _register_hospital(self, name, email, phone, verify_email=False, **extra):
        captured = []

        def _fake_send(to_email, subject, body_text, **_kwargs):
            captured.append(body_text)
            return {"sent": True}

        payload = {
            "hospital_name": name,
            "full_name": f"Dr. {name}",
            "email": email,
            "mobile_number": phone,
            "password": "Strong@Password1!",
            "confirm_password": "Strong@Password1!",
            "accepted_terms": True,
            "accepted_privacy": True,
        }
        payload.update(extra)
        with patch("services.hospital_service.send_email", side_effect=_fake_send):
            res = self.client.post("/api/hospitals/register", json=payload)
        self.assertEqual(res.status_code, 201, res.get_json())
        data = res.get_json()
        headers = {"Authorization": f"Bearer {data['access_token']}"}
        if verify_email:
            token = captured[0].split("token=")[1].splitlines()[0].strip()
            v = self.client.post("/api/auth/verify-email", json={"token": token})
            self.assertEqual(v.status_code, 200)
        return data["hospital"]["id"], headers

    def test_profile_validation_editing_auto_activation_and_docs_not_applicable(self):
        hid, headers = self._register_hospital("Clinic One", "clinic1@hosp.local", "+919811100001")

        # Email unverified -> normal workspace blocked, onboarding still accessible
        self.assertEqual(self.client.get("/api/patients", headers=headers).status_code, 403)
        me_before = self.client.get("/api/hospitals/me", headers=headers)
        self.assertEqual(me_before.status_code, 200)
        ob = me_before.get_json()["hospital"]["onboarding"]
        self.assertFalse(ob["email_verified"])
        self.assertFalse(ob["profile_completed"])
        self.assertFalse(ob["representative_completed"])
        self.assertFalse(ob["documents_completed"])
        self.assertFalse(ob["workspace_active"])

        # Complete profile validation fails when required fields missing
        bad_prof = self.client.put(
            "/api/hospitals/profile",
            headers=headers,
            json={"submit_for_review": True, "hospital_type": "Clinic"},
        )
        self.assertEqual(bad_prof.status_code, 400)
        self.assertIn("missing_fields", bad_prof.get_json()["details"])

        # Complete required fields (spoofing hospital_id=999 must be ignored!)
        good_prof = self.client.put(
            "/api/hospitals/profile",
            headers=headers,
            json={
                "hospital_id": 999,
                "official_name": "Clinic One Care",
                "hospital_type": "Clinic / Nursing Home",
                "registered_address": "15 Park Street",
                "city": "Pune",
                "state": "Maharashtra",
                "pin_code": "411004",
                "representative_name": "Dr. One",
                "representative_designation": "Director",
                "representative_email": "dr.one@hosp.local",
                "representative_phone": "+919811100002",
                "documents_not_applicable": True,
                "submit_for_review": True,
            },
        )
        self.assertEqual(good_prof.status_code, 200, good_prof.get_json())
        h_data = good_prof.get_json()["hospital"]
        self.assertEqual(h_data["id"], hid)
        self.assertEqual(h_data["official_name"], "Clinic One Care")
        self.assertTrue(h_data["onboarding"]["profile_completed"])
        self.assertTrue(h_data["onboarding"]["representative_completed"])
        self.assertTrue(h_data["onboarding"]["documents_not_applicable"])
        self.assertTrue(h_data["onboarding"]["documents_completed"])
        # Still awaits email verification before workspace_active flips True
        self.assertFalse(h_data["onboarding"]["workspace_active"])

        # Now verify email -> onboarding_completed_at automatically stamped & workspace ACTIVE!
        with db_cursor() as cur:
            cur.execute(
                "SELECT id FROM email_verification_tokens WHERE used_at IS NULL ORDER BY id DESC LIMIT 1"
            )
            self.assertIsNotNone(cur.fetchone())
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE admins SET email_verified = TRUE WHERE email = 'clinic1@hosp.local'")
        from services.hospital_service import evaluate_and_activate_hospital

        with self.app.app_context():
            activated = evaluate_and_activate_hospital(hid)
        self.assertEqual(activated["verification_status"], "active")
        self.assertTrue(activated["onboarding"]["workspace_active"])
        self.assertTrue(activated["onboarding"]["all_steps_complete"])
        self.assertIsNotNone(activated["onboarding_completed_at"])

        # Full workspace access immediately WITHOUT Platform Admin approval!
        for path in ("/api/patients", "/api/templates", "/api/campaigns", "/api/analytics/overview"):
            self.assertEqual(self.client.get(path, headers=headers).status_code, 200, path)

        # Platform Admin sees onboarding completion indicator without patient data
        plat_list = self.client.get("/api/platform/hospitals", headers=self.platform_headers)
        self.assertEqual(plat_list.status_code, 200)
        row = plat_list.get_json()["hospitals"][0]
        self.assertIsNotNone(row["onboarding_completed_at"])
        self.assertEqual(self.client.get("/api/patients", headers=self.platform_headers).status_code, 403)

    def test_document_upload_replace_download_validation_and_isolation(self):
        hid_a, headers_a = self._register_hospital("Doc Hosp A", "doca@hosp.local", "+919822200001", verify_email=True)
        hid_b, headers_b = self._register_hospital("Doc Hosp B", "docb@hosp.local", "+919822200002", verify_email=True)

        # Reject invalid extension, empty file, and mismatched magic bytes
        for fname, content in [
            ("malware.exe", b"MZ\x90\x00"),
            ("empty.pdf", b""),
            ("fake.pdf", b"not a real pdf"),
            ("../traversal.pdf", b"not a pdf"),
        ]:
            bad = self.client.post(
                "/api/hospitals/documents",
                headers=headers_a,
                data={"document_type": "registration_certificate", "file": (io.BytesIO(content), fname)},
                content_type="multipart/form-data",
            )
            self.assertEqual(bad.status_code, 400, f"expected 400 for {fname}")

        # Upload valid PDF + PNG for Hospital A
        up1 = self.client.post(
            "/api/hospitals/documents",
            headers=headers_a,
            data={"document_type": "registration_certificate", "file": (io.BytesIO(_pdf(b"v1")), "reg_v1.pdf")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up1.status_code, 201, up1.get_json())
        doc_id = up1.get_json()["document"]["id"]
        self.assertNotIn("storage_path", up1.get_json()["document"])

        # List own documents returns only Hospital A docs
        docs_a = self.client.get("/api/hospitals/documents", headers=headers_a).get_json()["documents"]
        docs_b = self.client.get("/api/hospitals/documents", headers=headers_b).get_json()["documents"]
        self.assertEqual(len(docs_a), 1)
        self.assertEqual(len(docs_b), 0)

        # Hospital B CANNOT download or replace Hospital A's document (404)
        self.assertEqual(
            self.client.get(f"/api/hospitals/documents/{doc_id}/download", headers=headers_b).status_code,
            404,
        )
        self.assertEqual(
            self.client.put(
                f"/api/hospitals/documents/{doc_id}",
                headers=headers_b,
                data={"file": (io.BytesIO(_png()), "hijack.png")},
                content_type="multipart/form-data",
            ).status_code,
            404,
        )

        # Hospital A replaces its own document cleanly
        rep = self.client.put(
            f"/api/hospitals/documents/{doc_id}",
            headers=headers_a,
            data={"document_type": "operating_licence", "file": (io.BytesIO(_pdf(b"v2-updated")), "licence_v2.pdf")},
            content_type="multipart/form-data",
        )
        self.assertEqual(rep.status_code, 200, rep.get_json())
        rep_doc = rep.get_json()["document"]
        self.assertEqual(rep_doc["id"], doc_id)
        self.assertEqual(rep_doc["document_type"], "operating_licence")
        self.assertEqual(rep_doc["original_filename"], "licence_v2.pdf")

        # Download returns updated v2 bytes with nosniff
        dl = self.client.get(f"/api/hospitals/documents/{doc_id}/download", headers=headers_a)
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(dl.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn(b"v2-updated", dl.data)
        dl.close()

        # Verify old replaced file was removed from private storage
        doc_dir = Path(self.tmp_storage) / "hospital_documents" / str(hid_a)
        self.assertEqual(len(list(doc_dir.iterdir())), 1)

    def test_existing_pending_migration_activates_eligible_and_preserves_suspended(self):
        hid_pending, headers_pending = self._register_hospital(
            "Legacy Pending", "legacy@hosp.local", "+919833300001", verify_email=True
        )
        hid_susp, headers_susp = self._register_hospital(
            "Suspended Hosp", "susp@hosp.local", "+919833300002", verify_email=True
        )

        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE hospitals SET verification_status = 'pending', onboarding_completed_at = NULL WHERE id = %s", (hid_pending,))
            cur.execute("UPDATE hospitals SET verification_status = 'suspended', is_active = FALSE WHERE id = %s", (hid_susp,))

        # Run migration 008 idempotently
        mig008_path = Path(_mig_path[0]) / "008_self_service_activation.py"
        mig008 = _load_python_migration(mig008_path)
        with db_cursor(commit=True) as cur:
            mig008.upgrade(cur)

        with db_cursor() as cur:
            cur.execute("SELECT id, verification_status, is_active FROM hospitals WHERE id IN (%s, %s)", (hid_pending, hid_susp))
            rows = {r["id"]: r for r in cur.fetchall()}

        self.assertEqual(rows[hid_pending]["verification_status"], "active")
        self.assertTrue(rows[hid_pending]["is_active"])
        self.assertEqual(rows[hid_susp]["verification_status"], "suspended")
        self.assertFalse(rows[hid_susp]["is_active"])

        # Activated legacy hospital works immediately; suspended hospital stays blocked (403)
        self.assertEqual(self.client.get("/api/patients", headers=headers_pending).status_code, 200)
        self.assertEqual(self.client.get("/api/patients", headers=headers_susp).status_code, 403)


if __name__ == "__main__":
    unittest.main()
