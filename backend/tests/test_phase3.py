"""Phase 3 tests: extended patients, CSV mapping/export, segments, encrypted WhatsApp config,
per-hospital webhook routing, campaign approval, and durable MySQL dispatch queue."""

import hashlib
import hmac
import io
import json
import os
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
from services.dispatch_queue_service import claim_next_jobs, enqueue_campaign_jobs, process_dispatch_queue
from services.rate_limiter import limiter


def _sign(raw_bytes, secret):
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw_bytes, hashlib.sha256).hexdigest()


class Phase3TestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_test_database()
        cls.app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "SECRET_KEY": "phase3-test-secret-key-at-least-32-chars",
                "CREDENTIALS_ENCRYPTION_KEY": "phase3-test-fernet-passphrase-for-suite",
                "ALLOW_UNSIGNED_WEBHOOKS": False,
                "CAMPAIGN_DISPATCH_RATE_DELAY_SECONDS": 0.0,
            },
        )
        cls.client = cls.app.test_client()

    def setUp(self):
        limiter.reset()
        self._truncate_all()
        p = self.client.post(
            "/api/auth/register",
            json={"full_name": "Plat", "email": "plat@p3.local", "password": "StrongPassword123!"},
        )
        self.platform_headers = {"Authorization": f"Bearer {p.get_json()['access_token']}"}
        self.hid_a, self.headers_a = self._setup_verified_hospital("Alpha Hosp", "a@p3.local", "9810001001")
        self.hid_b, self.headers_b = self._setup_verified_hospital("Beta Hosp", "b@p3.local", "9810001002")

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

    def _setup_verified_hospital(self, name, email, phone):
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
        self.client.patch(
            f"/api/platform/hospitals/{hid}/status",
            headers=self.platform_headers,
            json={"status": "verified"},
        )
        return hid, {"Authorization": f"Bearer {reg.get_json()['access_token']}"}

    def test_patient_fields_csv_mapping_export_and_segment_isolation(self):
        # Create patient with DOB, gender, email, tags
        p1 = self.client.post(
            "/api/patients",
            headers=self.headers_a,
            json={
                "full_name": "Sunita Rao",
                "phone_number": "9820010001",
                "email": "sunita@example.com",
                "date_of_birth": "1970-03-10",
                "gender": "female",
                "category": "preventive",
                "tags": "Senior;Cardio-Check",
                "consent_status": "opted_in",
            },
        )
        self.assertEqual(p1.status_code, 201, p1.get_json())
        self.assertGreaterEqual(p1.get_json()["patient"]["age"], 50)

        # CSV import with custom column mapping
        csv_bytes = (
            b"Name,Mobile,Mail,Years,Sex,Labels,OptIn\n"
            b"Vikram Joshi,+919820010002,v@example.com,62,male,senior;followup,opted_in\n"
            b"Pending Guest,+919820010003,,28,male,senior,\n"
        )
        mapping = {
            "full_name": "Name",
            "phone_number": "Mobile",
            "email": "Mail",
            "age": "Years",
            "gender": "Sex",
            "tags": "Labels",
            "consent_status": "OptIn",
        }
        imp = self.client.post(
            "/api/patients/import-csv",
            headers=self.headers_a,
            data={
                "file": (io.BytesIO(csv_bytes), "mapped.csv"),
                "duplicate_mode": "skip",
                "column_mapping": json.dumps(mapping),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(imp.status_code, 200, imp.get_json())
        self.assertEqual(imp.get_json()["summary"]["inserted"], 2)

        # Normalized tag list & export CSV
        tags_a = self.client.get("/api/patients/tags", headers=self.headers_a).get_json()["tags"]
        self.assertIn("senior", {t["tag"] for t in tags_a})
        exp = self.client.get("/api/patients/export-csv", headers=self.headers_a)
        self.assertEqual(exp.status_code, 200)
        self.assertIn("Sunita Rao", exp.get_data(as_text=True))

        # Reusable segment: tag=senior, min_age=50 -> 2 eligible, 1 pending excluded
        seg = self.client.post(
            "/api/segments",
            headers=self.headers_a,
            json={
                "name": "Senior Checkup",
                "filter_rules": {"tags": "senior", "min_age": 50},
            },
        )
        self.assertEqual(seg.status_code, 201, seg.get_json())
        seg_id = seg.get_json()["segment"]["id"]
        self.assertEqual(seg.get_json()["segment"]["cached_count"], 2)

        # Hospital B CANNOT view or delete Hospital A's segment
        self.assertEqual(self.client.get(f"/api/segments/{seg_id}", headers=self.headers_b).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/segments/{seg_id}", headers=self.headers_b).status_code, 404)

    def test_whatsapp_credential_encryption_validation_and_webhook_routing(self):
        # Save credentials for Hospital A & Hospital B
        cfg_a = self.client.put(
            "/api/whatsapp/config",
            headers=self.headers_a,
            json={
                "waba_id": "WABA_A",
                "phone_number_id": "PNID_ALPHA",
                "access_token": "SECRET_TOKEN_ALPHA_123",
                "app_secret": "APP_SECRET_ALPHA",
                "webhook_verify_token": "VERIFY_ALPHA",
            },
        )
        self.assertEqual(cfg_a.status_code, 200, cfg_a.get_json())
        body_text = cfg_a.get_data(as_text=True)
        # Raw secrets MUST NEVER appear in API response!
        self.assertNotIn("SECRET_TOKEN_ALPHA_123", body_text)
        self.assertNotIn("APP_SECRET_ALPHA", body_text)
        self.assertNotIn("VERIFY_ALPHA", body_text)
        self.assertTrue(cfg_a.get_json()["config"]["has_access_token"])

        # Raw DB column MUST be encrypted ciphertext, NOT plaintext!
        with db_cursor() as cur:
            cur.execute(
                "SELECT access_token_encrypted, app_secret_encrypted FROM hospital_whatsapp_configs WHERE hospital_id = %s",
                (self.hid_a,),
            )
            row = cur.fetchone()
            self.assertNotIn("SECRET_TOKEN_ALPHA_123", row["access_token_encrypted"])
            self.assertNotIn("APP_SECRET_ALPHA", row["app_secret_encrypted"])

        # Hospital B CANNOT reuse Hospital A's phone_number_id (409)
        self.assertEqual(
            self.client.put(
                "/api/whatsapp/config",
                headers=self.headers_b,
                json={"phone_number_id": "PNID_ALPHA", "access_token": "TOKEN_B"},
            ).status_code,
            409,
        )
        # Set Hospital B's own unique config
        self.assertEqual(
            self.client.put(
                "/api/whatsapp/config",
                headers=self.headers_b,
                json={
                    "waba_id": "WABA_B",
                    "phone_number_id": "PNID_BETA",
                    "access_token": "TOKEN_BETA",
                    "app_secret": "APP_SECRET_BETA",
                    "webhook_verify_token": "VERIFY_BETA",
                },
            ).status_code,
            200,
        )

        # Read-only validation mocks Meta GET (never sends a message)
        mock_resp = MagicMock(status_code=200, content=b'{"id":"PNID_ALPHA","verified_name":"Alpha Hospital"}')
        mock_resp.json.return_value = {"id": "PNID_ALPHA", "verified_name": "Alpha Hospital"}
        with patch("services.whatsapp_service.requests.get", return_value=mock_resp):
            val = self.client.post("/api/whatsapp/config/validate", headers=self.headers_a)
            self.assertEqual(val.status_code, 200)
            self.assertTrue(val.get_json()["valid"])

        # Create identical phone number in BOTH hospitals; STOP routed to Alpha MUST NOT opt out Beta!
        pa = self.client.post("/api/patients", headers=self.headers_a, json={"full_name": "PA", "phone_number": "9911001100", "consent_status": "opted_in"}).get_json()["patient"]
        pb = self.client.post("/api/patients", headers=self.headers_b, json={"full_name": "PB", "phone_number": "9911001100", "consent_status": "opted_in"}).get_json()["patient"]

        wh_payload = json.dumps({
            "entry": [{
                "changes": [{
                    "value": {
                        "metadata": {"phone_number_id": "PNID_ALPHA"},
                        "messages": [{"id": "wamid.STOP_A", "from": "919911001100", "text": {"body": "STOP"}}],
                    }
                }]
            }]
        }).encode("utf-8")

        # Signed with Beta's secret -> MUST REJECT (403)!
        self.assertEqual(
            self.client.post(
                "/api/webhooks/whatsapp",
                data=wh_payload,
                content_type="application/json",
                headers={"X-Hub-Signature-256": _sign(wh_payload, "APP_SECRET_BETA")},
            ).status_code,
            403,
        )
        # Signed with Alpha's secret -> accepted & routed strictly to Alpha!
        ok = self.client.post(
            "/api/webhooks/whatsapp",
            data=wh_payload,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(wh_payload, "APP_SECRET_ALPHA")},
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.get_json()["routed_hospital_id"], self.hid_a)
        self.assertEqual(self.client.get(f"/api/patients/{pa['id']}", headers=self.headers_a).get_json()["patient"]["consent_status"], "opted_out")
        self.assertEqual(self.client.get(f"/api/patients/{pb['id']}", headers=self.headers_b).get_json()["patient"]["consent_status"], "opted_in")

    def test_campaign_edit_duplicate_approval_and_queue_retries_recovery(self):
        p = self.client.post(
            "/api/patients",
            headers=self.headers_a,
            json={"full_name": "Queue Patient", "phone_number": "9922002200", "consent_status": "opted_in"},
        ).get_json()["patient"]
        tpl = self.client.post(
            "/api/templates",
            headers=self.headers_a,
            json={"name": "queue_tpl", "body_text": "Hi {{1}}", "approval_status": "APPROVED"},
        ).get_json()["template"]

        draft = self.client.post(
            "/api/campaigns",
            headers=self.headers_a,
            json={"name": "Initial Draft", "template_id": tpl["id"], "patient_ids": [p["id"]]},
        ).get_json()["campaign"]
        cid = draft["id"]

        # Edit & duplicate draft
        edited = self.client.put(f"/api/campaigns/{cid}", headers=self.headers_a, json={"name": "Edited Draft"})
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.get_json()["campaign"]["name"], "Edited Draft")
        cloned = self.client.post(f"/api/campaigns/{cid}/duplicate", headers=self.headers_a)
        self.assertEqual(cloned.status_code, 201)
        self.assertEqual(cloned.get_json()["campaign"]["status"], "draft")

        # Preview endpoint works
        prev = self.client.get(f"/api/campaigns/{cid}/preview", headers=self.headers_a)
        self.assertEqual(prev.status_code, 200)
        self.assertEqual(prev.get_json()["eligible_count"], 1)

        # Approve & enqueue jobs directly to test retry backoff, permanent failure, and stale recovery
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/approve", headers=self.headers_a).status_code, 200)
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE campaigns SET status = 'running' WHERE id = %s", (cid,))
        self.assertEqual(enqueue_campaign_jobs(self.hid_a, cid), 1)
        # Re-enqueueing MUST be idempotent (0 new duplicates)
        self.assertEqual(enqueue_campaign_jobs(self.hid_a, cid), 0)

        # Simulate temporary failure -> scheduled retry (not failed permanently)
        with self.app.app_context(), patch(
            "services.dispatch_queue_service.send_template_message",
            return_value={
                "success": False,
                "permanent": False,
                "error_code": "503",
                "error_message": "Temporary Meta outage",
                "payload": {},
            },
        ):
            s1 = process_dispatch_queue(campaign_id=cid, backoff_base_seconds=0)
            self.assertEqual(s1["retried"], 1)

        # Simulate stale processing job left behind after server crash/restart -> recovered!
        with db_cursor(commit=True) as cur:
            cur.execute(
                """
                UPDATE dispatch_jobs
                SET status = 'processing',
                    claim_token = 'crashed-worker',
                    locked_at = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 600 SECOND),
                    next_attempt_at = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 60 SECOND)
                WHERE campaign_id = %s
                """,
                (cid,),
            )

        with self.app.app_context(), patch(
            "services.dispatch_queue_service.send_template_message",
            return_value={
                "success": True,
                "permanent": False,
                "message_id": "wamid.RECOVERED_OK",
                "payload": {},
                "response": {"messages": [{"id": "wamid.RECOVERED_OK"}]},
            },
        ):
            s2 = process_dispatch_queue(campaign_id=cid)
            self.assertEqual(s2["recovered"], 1)
            self.assertEqual(s2["sent"], 1)

        final_camp = self.client.get(f"/api/campaigns/{cid}", headers=self.headers_a).get_json()["campaign"]
        self.assertEqual(final_camp["status"], "completed")
        self.assertEqual(final_camp["sent_count"], 1)

        # Permanent error on cloned campaign fails immediately without infinite retries
        clone_id = cloned.get_json()["campaign"]["id"]
        self.assertEqual(self.client.post(f"/api/campaigns/{clone_id}/approve", headers=self.headers_a).status_code, 200)
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE campaigns SET status = 'running' WHERE id = %s", (clone_id,))
        enqueue_campaign_jobs(self.hid_a, clone_id)
        with self.app.app_context(), patch(
            "services.dispatch_queue_service.send_template_message",
            return_value={
                "success": False,
                "permanent": True,
                "error_code": "100",
                "error_message": "Invalid template parameter",
                "payload": {},
            },
        ):
            s3 = process_dispatch_queue(campaign_id=clone_id)
            self.assertEqual(s3["failed"], 1)
            self.assertEqual(s3["retried"], 0)
        self.assertEqual(claim_next_jobs(campaign_id=clone_id), [])

    def test_cross_hospital_campaign_access_and_expired_tokens(self):
        # Cross-hospital campaign & patient_ids isolation
        pa = self.client.post(
            "/api/patients",
            headers=self.headers_a,
            json={"full_name": "Alpha Only", "phone_number": "9933003300", "consent_status": "opted_in"},
        ).get_json()["patient"]
        tpl_a = self.client.post(
            "/api/templates",
            headers=self.headers_a,
            json={"name": "alpha_only_tpl", "body_text": "Hi {{1}}", "approval_status": "APPROVED"},
        ).get_json()["template"]
        tpl_b = self.client.post(
            "/api/templates",
            headers=self.headers_b,
            json={"name": "beta_own_tpl", "body_text": "Hi {{1}}", "approval_status": "APPROVED"},
        ).get_json()["template"]
        camp_a = self.client.post(
            "/api/campaigns",
            headers=self.headers_a,
            json={"name": "Alpha Private Campaign", "template_id": tpl_a["id"], "patient_ids": [pa["id"]]},
        ).get_json()["campaign"]

        # Hospital B cannot read/edit/approve/send/delete Hospital A's campaign
        for method, path in [
            ("GET", f"/api/campaigns/{camp_a['id']}"),
            ("PUT", f"/api/campaigns/{camp_a['id']}"),
            ("POST", f"/api/campaigns/{camp_a['id']}/approve"),
            ("POST", f"/api/campaigns/{camp_a['id']}/send"),
            ("DELETE", f"/api/campaigns/{camp_a['id']}"),
        ]:
            resp = getattr(self.client, method.lower())(path, headers=self.headers_b, json={"name": "Hijack"})
            self.assertEqual(resp.status_code, 404, f"{method} {path} returned {resp.status_code}")

        # Hospital B cannot sneak Hospital A's patient_id into its own campaign
        cross_pat = self.client.post(
            "/api/campaigns",
            headers=self.headers_b,
            json={"name": "Sneak", "template_id": tpl_b["id"], "patient_ids": [pa["id"]]},
        )
        self.assertEqual(cross_pat.status_code, 400)

        # Expired email verification and password reset tokens MUST be rejected (400)
        from services.token_service import create_email_verification_token, create_password_reset_token

        with db_cursor() as cur:
            cur.execute("SELECT id FROM admins WHERE email = 'b@p3.local'")
            uid_b = cur.fetchone()["id"]
        raw_ev, _ = create_email_verification_token(uid_b, ttl_hours=-1)
        raw_pr, _ = create_password_reset_token(uid_b, ttl_minutes=-1)
        self.assertEqual(self.client.post("/api/auth/verify-email", json={"token": raw_ev}).status_code, 400)
        self.assertEqual(
            self.client.post(
                "/api/auth/reset-password",
                json={"token": raw_pr, "new_password": "Expired@Password9!"},
            ).status_code,
            400,
        )


if __name__ == "__main__":
    unittest.main()
