"""Phase 6 tests: WhatsApp Business Cloud API configuration, verification, webhook idempotency,
test message authorization, template sync isolation, Platform Admin health, and demo honesty."""

import hashlib
import hmac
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
from services.rate_limiter import limiter


def _sign(raw_bytes, secret):
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw_bytes, hashlib.sha256).hexdigest()


class Phase6WhatsappTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_test_database()
        cls.app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "SECRET_KEY": "phase6-test-secret-key-at-least-32-chars",
                "CREDENTIALS_ENCRYPTION_KEY": "phase6-test-fernet-passphrase-for-suite",
                "ALLOW_UNSIGNED_WEBHOOKS": False,
                "SIMULATED_WHATSAPP_DISPATCH": False,
                "CAMPAIGN_DISPATCH_RATE_DELAY_SECONDS": 0.0,
            },
        )
        cls.client = cls.app.test_client()

    def setUp(self):
        limiter.reset()
        self.app.config["SIMULATED_WHATSAPP_DISPATCH"] = False
        self._truncate_all()

        plat = self.client.post(
            "/api/auth/register",
            json={"full_name": "Platform", "email": "plat@p6.local", "password": "StrongPassword123!"},
        )
        self.platform_headers = {"Authorization": f"Bearer {plat.get_json()['access_token']}"}
        self.hid_a, self.headers_a = self._register_hospital("Apex Care", "a@p6.local", "9820001001")
        self.hid_b, self.headers_b = self._register_hospital("Bridge Clinic", "b@p6.local", "9820001002")

        # Create campaign_manager and staff accounts under Hospital A
        cm = self.client.post(
            "/api/auth/register",
            headers=self.headers_a,
            json={"full_name": "CM", "email": "cm@p6.local", "password": "StrongPassword123!", "role": "campaign_manager"},
        )
        self.assertEqual(cm.status_code, 201, cm.get_json())
        self.headers_cm = {"Authorization": f"Bearer {cm.get_json()['access_token']}"}

        st = self.client.post(
            "/api/auth/register",
            headers=self.headers_a,
            json={"full_name": "Staff", "email": "staff@p6.local", "password": "StrongPassword123!", "role": "staff"},
        )
        self.assertEqual(st.status_code, 201, st.get_json())
        self.headers_staff = {"Authorization": f"Bearer {st.get_json()['access_token']}"}

    def _truncate_all(self):
        with db_cursor(commit=True) as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS = 0")
            for table in (
                "webhook_events",
                "dispatch_jobs",
                "admin_audit_logs",
                "revoked_tokens",
                "email_verification_tokens",
                "password_reset_tokens",
                "password_reset_otps",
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

    def _register_hospital(self, name, email, phone):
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
        hid = reg.get_json()["hospital"]["id"]
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE admins SET email_verified = TRUE WHERE email = %s", (email,))
        return hid, {"Authorization": f"Bearer {reg.get_json()['access_token']}"}

    def _save_config(self, headers, waba, pnid, token, secret, verify_token, extra=None):
        payload = {
            "api_version": "v21.0",
            "waba_id": waba,
            "phone_number_id": pnid,
            "access_token": token,
            "app_secret": secret,
            "webhook_verify_token": verify_token,
        }
        if extra:
            payload.update(extra)
        return self.client.put("/api/whatsapp/config", headers=headers, json=payload)

    def _mock_connected(self, headers, pnid="PNID_A", waba="WABA_A"):
        phone_resp = MagicMock(status_code=200, content=b'{"id":"1"}')
        phone_resp.json.return_value = {
            "id": pnid,
            "display_phone_number": "+91 98200 01001",
            "verified_name": "Apex Care Hospital",
        }
        waba_resp = MagicMock(status_code=200, content=b'{"id":"2"}')
        waba_resp.json.return_value = {"id": waba, "name": "Apex WABA"}

        def fake_get(url, **kwargs):
            return waba_resp if waba in url else phone_resp

        with patch("services.whatsapp_service.requests.get", side_effect=fake_get):
            return self.client.post("/api/whatsapp/config/validate", headers=headers)

    def test_encryption_masking_spoofed_hospital_id_and_verification_states(self):
        # Spoofing hospital_id in body MUST NOT overwrite Hospital B!
        res = self._save_config(
            self.headers_a,
            "WABA_A",
            "PNID_A",
            "SUPER_SECRET_TOKEN_A",
            "APP_SECRET_A",
            "VERIFY_TOK_A",
            extra={"hospital_id": self.hid_b},
        )
        self.assertEqual(res.status_code, 200, res.get_json())
        body = res.get_data(as_text=True)
        for secret in ("SUPER_SECRET_TOKEN_A", "APP_SECRET_A", "VERIFY_TOK_A"):
            self.assertNotIn(secret, body)

        cfg = res.get_json()["config"]
        # Saving MUST set verification_required — NEVER connected!
        self.assertEqual(cfg["connection_status"], "verification_required")
        self.assertTrue(cfg["webhook_configured"])

        # Hospital B must remain not_configured
        cfg_b = self.client.get("/api/whatsapp/config", headers=self.headers_b).get_json()["config"]
        self.assertEqual(cfg_b["connection_status"], "not_configured")

        # Database stores ciphertext, not plaintext
        with db_cursor() as cur:
            cur.execute(
                "SELECT access_token_encrypted, app_secret_encrypted, webhook_verify_token_encrypted FROM hospital_whatsapp_configs WHERE hospital_id = %s",
                (self.hid_a,),
            )
            row = cur.fetchone()
            self.assertNotIn("SUPER_SECRET_TOKEN_A", row["access_token_encrypted"])
            self.assertNotIn("APP_SECRET_A", row["app_secret_encrypted"])
            self.assertNotIn("VERIFY_TOK_A", row["webhook_verify_token_encrypted"])

        # Invalid/expired token (HTTP 401 / Meta error 190) -> token_invalid
        bad_tok = MagicMock(status_code=401, content=b'{"error":{"code":190}}')
        bad_tok.json.return_value = {"error": {"code": 190, "error_subcode": 463, "message": "Token expired"}}
        with patch("services.whatsapp_service.requests.get", return_value=bad_tok):
            val_bad = self.client.post("/api/whatsapp/config/validate", headers=self.headers_a)
            self.assertEqual(val_bad.status_code, 200)
            self.assertFalse(val_bad.get_json()["valid"])
            self.assertEqual(val_bad.get_json()["connection_status"], "token_invalid")

        # Missing permissions (HTTP 403) -> connection_failed
        perm_err = MagicMock(status_code=403, content=b'{"error":{"code":200}}')
        perm_err.json.return_value = {"error": {"code": 200, "message": "Permission denied"}}
        with patch("services.whatsapp_service.requests.get", return_value=perm_err):
            val_perm = self.client.post("/api/whatsapp/config/validate", headers=self.headers_a)
            self.assertEqual(val_perm.get_json()["connection_status"], "connection_failed")

        # Successful phone + WABA verification -> connected with metadata
        val_ok = self._mock_connected(self.headers_a)
        self.assertEqual(val_ok.status_code, 200)
        self.assertTrue(val_ok.get_json()["valid"])
        self.assertEqual(val_ok.get_json()["connection_status"], "connected")
        self.assertEqual(val_ok.get_json()["config"]["verified_name"], "Apex Care Hospital")
        self.assertIsNotNone(val_ok.get_json()["config"]["last_success_at"])

        # Updating access token resets connection_status back to verification_required
        updated = self.client.put(
            "/api/whatsapp/config",
            headers=self.headers_a,
            json={"access_token": "NEW_ROTATED_TOKEN"},
        )
        self.assertEqual(updated.get_json()["config"]["connection_status"], "verification_required")

    def test_demo_mode_honesty_never_fakes_connection_or_delivery(self):
        self._save_config(self.headers_a, "WABA_A", "PNID_A", "TOK_A", "SEC_A", "VER_A")
        self.app.config["SIMULATED_WHATSAPP_DISPATCH"] = True

        val = self.client.post("/api/whatsapp/config/validate", headers=self.headers_a)
        self.assertEqual(val.status_code, 200)
        self.assertFalse(val.get_json()["valid"])
        self.assertTrue(val.get_json()["simulated"])
        self.assertEqual(val.get_json()["config"]["connection_status"], "verification_required")

        test_msg = self.client.post(
            "/api/whatsapp/config/test-message",
            headers=self.headers_a,
            json={"to_phone": "+919820012345"},
        )
        self.assertEqual(test_msg.status_code, 200)
        self.assertTrue(test_msg.get_json()["simulated"])
        self.assertFalse(test_msg.get_json()["sent_via_meta"])

    def test_webhook_get_signature_tenant_isolation_idempotency_and_stop_start(self):
        self._save_config(self.headers_a, "WABA_A", "PNID_A", "TOK_A", "SEC_A", "VER_A")
        self._save_config(self.headers_b, "WABA_B", "PNID_B", "TOK_B", "SEC_B", "VER_B")

        # GET verification challenge
        ok_get = self.client.get(
            f"/api/webhooks/whatsapp/{self.hid_a}?hub.mode=subscribe&hub.verify_token=VER_A&hub.challenge=CHAL_123"
        )
        self.assertEqual(ok_get.status_code, 200)
        self.assertEqual(ok_get.get_data(as_text=True), "CHAL_123")

        bad_get = self.client.get(
            f"/api/webhooks/whatsapp/{self.hid_a}?hub.mode=subscribe&hub.verify_token=WRONG&hub.challenge=CHAL_123"
        )
        self.assertEqual(bad_get.status_code, 403)

        # Create same phone number in both hospitals
        pa = self.client.post(
            "/api/patients",
            headers=self.headers_a,
            json={"full_name": "Patient A", "phone_number": "9811112222", "consent_status": "opted_in"},
        ).get_json()["patient"]
        pb = self.client.post(
            "/api/patients",
            headers=self.headers_b,
            json={"full_name": "Patient B", "phone_number": "9811112222", "consent_status": "opted_in"},
        ).get_json()["patient"]

        # Payload has spoofed hospital_id=B at root, but verified metadata phone_number_id=PNID_A
        stop_raw = json.dumps({
            "hospital_id": self.hid_b,
            "entry": [{
                "changes": [{
                    "value": {
                        "metadata": {"phone_number_id": "PNID_A"},
                        "messages": [{"id": "wamid.DUP_STOP_1", "from": "919811112222", "text": {"body": "unsubscribe"}}],
                    }
                }]
            }],
        }).encode("utf-8")

        # Missing signature -> 403 (fail-closed)
        self.assertEqual(
            self.client.post("/api/webhooks/whatsapp", data=stop_raw, content_type="application/json").status_code,
            403,
        )

        # Cross-hospital path spoofing: posting PNID_A to Hospital B's webhook URL -> 403
        self.assertEqual(
            self.client.post(
                f"/api/webhooks/whatsapp/{self.hid_b}",
                data=stop_raw,
                content_type="application/json",
                headers={"X-Hub-Signature-256": _sign(stop_raw, "SEC_B")},
            ).status_code,
            403,
        )

        # Valid signed unified webhook -> routed to Hospital A ONLY
        r1 = self.client.post(
            "/api/webhooks/whatsapp",
            data=stop_raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(stop_raw, "SEC_A")},
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.get_json()["routed_hospital_id"], self.hid_a)
        self.assertEqual(r1.get_json()["messages_processed"], 1)
        self.assertEqual(r1.get_json()["duplicates_skipped"], 0)

        # Duplicate delivery -> skipped idempotently!
        r2 = self.client.post(
            "/api/webhooks/whatsapp",
            data=stop_raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(stop_raw, "SEC_A")},
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.get_json()["messages_processed"], 0)
        self.assertEqual(r2.get_json()["duplicates_skipped"], 1)

        with db_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM message_logs WHERE whatsapp_message_id = 'wamid.DUP_STOP_1'")
            self.assertEqual(cur.fetchone()["cnt"], 1)

        # Patient A is opted out; Patient B is untouched!
        self.assertEqual(self.client.get(f"/api/patients/{pa['id']}", headers=self.headers_a).get_json()["patient"]["consent_status"], "opted_out")
        self.assertEqual(self.client.get(f"/api/patients/{pb['id']}", headers=self.headers_b).get_json()["patient"]["consent_status"], "opted_in")

        # last_webhook_at was updated for Hospital A only
        self.assertIsNotNone(self.client.get("/api/whatsapp/config", headers=self.headers_a).get_json()["config"]["last_webhook_at"])
        self.assertIsNone(self.client.get("/api/whatsapp/config", headers=self.headers_b).get_json()["config"]["last_webhook_at"])

        # START re-opts-in Patient A
        start_raw = json.dumps({
            "entry": [{
                "changes": [{
                    "value": {
                        "metadata": {"phone_number_id": "PNID_A"},
                        "messages": [{"id": "wamid.START_1", "from": "919811112222", "text": {"body": "START"}}],
                    }
                }]
            }],
        }).encode("utf-8")
        self.assertEqual(
            self.client.post(
                "/api/webhooks/whatsapp",
                data=start_raw,
                content_type="application/json",
                headers={"X-Hub-Signature-256": _sign(start_raw, "SEC_A")},
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get(f"/api/patients/{pa['id']}", headers=self.headers_a).get_json()["patient"]["consent_status"], "opted_in")

    def test_test_message_rbac_and_verification_requirement(self):
        self._save_config(self.headers_a, "WABA_A", "PNID_A", "TOK_A", "SEC_A", "VER_A")

        # staff and campaign_manager cannot manage config or send test messages
        for hdrs in (self.headers_cm, self.headers_staff):
            self.assertEqual(self.client.get("/api/whatsapp/config", headers=hdrs).status_code, 403)
            self.assertEqual(self.client.delete("/api/whatsapp/config", headers=hdrs).status_code, 403)
            self.assertEqual(
                self.client.post("/api/whatsapp/config/test-message", headers=hdrs, json={"to_phone": "+919820012345"}).status_code,
                403,
            )

        # Unverified config cannot send test message
        unver = self.client.post(
            "/api/whatsapp/config/test-message",
            headers=self.headers_a,
            json={"to_phone": "+919820012345"},
        )
        self.assertEqual(unver.status_code, 400)

        # Verify connection then send test message (mocked Meta success & rejection)
        self._mock_connected(self.headers_a)
        ok_send = MagicMock(status_code=200, content=b'{"messages":[{"id":"wamid.TEST_OK"}]}')
        ok_send.json.return_value = {"messages": [{"id": "wamid.TEST_OK"}]}
        with patch("services.whatsapp_service.requests.post", return_value=ok_send):
            sent = self.client.post(
                "/api/whatsapp/config/test-message",
                headers=self.headers_a,
                json={"to_phone": "9820012345", "template_name": "hello_world"},
            )
            self.assertEqual(sent.status_code, 200)
            self.assertTrue(sent.get_json()["sent_via_meta"])
            self.assertEqual(sent.get_json()["message_id"], "wamid.TEST_OK")

        fail_send = MagicMock(status_code=400, content=b'{"error":{"code":132001}}')
        fail_send.json.return_value = {"error": {"code": 132001, "message": "Template name does not exist"}}
        with patch("services.whatsapp_service.requests.post", return_value=fail_send):
            rej = self.client.post(
                "/api/whatsapp/config/test-message",
                headers=self.headers_a,
                json={"to_phone": "9820012345", "template_name": "missing_tpl"},
            )
            self.assertEqual(rej.status_code, 502)
            self.assertFalse(rej.get_json()["sent_via_meta"])

    def test_template_sync_isolation_platform_health_disconnect_and_audit(self):
        self._save_config(self.headers_a, "WABA_A", "PNID_A", "TOK_A_SECRET", "SEC_A_SECRET", "VER_A_SECRET")
        self._save_config(self.headers_b, "WABA_B", "PNID_B", "TOK_B_SECRET", "SEC_B_SECRET", "VER_B_SECRET")
        self._mock_connected(self.headers_a)

        # Template sync uses Hospital A's own token and WABA
        sync_resp = MagicMock(status_code=200, content=b'{"data":[]}')
        sync_resp.json.return_value = {
            "data": [{
                "id": "meta_1",
                "name": "apex_reminder",
                "language": "en",
                "category": "UTILITY",
                "status": "APPROVED",
                "components": [{"type": "BODY", "text": "Reminder for {{1}}"}],
            }]
        }
        with patch("services.whatsapp_service.requests.get", return_value=sync_resp) as mock_get:
            res = self.client.post("/api/whatsapp/sync-templates", headers=self.headers_a)
            self.assertEqual(res.status_code, 200)
            called_url = mock_get.call_args[0][0]
            called_auth = mock_get.call_args[1]["headers"]["Authorization"]
            self.assertIn("WABA_A", called_url)
            self.assertEqual(called_auth, "Bearer TOK_A_SECRET")

        # Hospital B cannot see Hospital A's synced template
        tpls_b = self.client.get("/api/templates", headers=self.headers_b).get_json()["templates"]
        self.assertEqual(len(tpls_b), 0)

        # Sync 401/190 marks Hospital A token_invalid
        exp_resp = MagicMock(status_code=401, content=b'{"error":{"code":190}}')
        exp_resp.json.return_value = {"error": {"code": 190, "message": "Expired"}}
        with patch("services.whatsapp_service.requests.get", return_value=exp_resp):
            bad_sync = self.client.post("/api/whatsapp/sync-templates", headers=self.headers_a)
            self.assertEqual(bad_sync.status_code, 502)
        self.assertEqual(
            self.client.get("/api/whatsapp/config", headers=self.headers_a).get_json()["config"]["connection_status"],
            "token_invalid",
        )

        # Platform Admin health view exposes metadata ONLY (no secrets, no phone numbers!)
        self.assertEqual(self.client.get("/api/platform/whatsapp-health", headers=self.headers_a).status_code, 403)
        health = self.client.get("/api/platform/whatsapp-health", headers=self.platform_headers)
        self.assertEqual(health.status_code, 200)
        health_text = health.get_data(as_text=True)
        for leak in ("TOK_A_SECRET", "SEC_A_SECRET", "VER_A_SECRET", "TOK_B_SECRET", "PNID_A", "WABA_A"):
            self.assertNotIn(leak, health_text)
        rows = {r["hospital_id"]: r for r in health.get_json()["hospitals"]}
        self.assertEqual(rows[self.hid_a]["connection_status"], "token_invalid")
        self.assertEqual(rows[self.hid_b]["connection_status"], "verification_required")

        # Disconnect Hospital A without affecting Hospital B
        del_res = self.client.delete("/api/whatsapp/config", headers=self.headers_a)
        self.assertEqual(del_res.status_code, 200)
        self.assertTrue(del_res.get_json()["removed"])
        self.assertEqual(del_res.get_json()["config"]["connection_status"], "not_configured")
        self.assertTrue(self.client.get("/api/whatsapp/config", headers=self.headers_b).get_json()["config"]["configured"])

        # Audit logs recorded with no raw secrets
        with db_cursor() as cur:
            cur.execute("SELECT action, details_json FROM admin_audit_logs WHERE hospital_id = %s", (self.hid_a,))
            logs = cur.fetchall()
            actions = {l["action"] for l in logs}
            self.assertIn("whatsapp.config_updated", actions)
            self.assertIn("whatsapp.config_validated", actions)
            self.assertIn("whatsapp.config_removed", actions)
            all_details = " ".join(str(l["details_json"] or "") for l in logs)
            for leak in ("TOK_A_SECRET", "SEC_A_SECRET", "VER_A_SECRET"):
                self.assertNotIn(leak, all_details)


if __name__ == "__main__":
    unittest.main()
