"""Phase 4 tests: Simplified WhatsApp communication preference (subscribed / unsubscribed),
STOP / UNSUBSCRIBE webhook opt-out, ordinary message safety, re-opt-in,
cross-hospital webhook isolation, and live dispatch eligibility recheck.
"""

import hashlib
import hmac
import json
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


def _sign(body_bytes, secret):
    digest = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class Phase4SubscriptionTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_test_database()
        cls.tmp_storage = tempfile.mkdtemp(prefix="hospivexa_phase4_")
        cls.app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "APP_ENV": "demo",
                "SIMULATED_WHATSAPP_DISPATCH": True,
                "PRIVATE_STORAGE_DIR": cls.tmp_storage,
                "LOCAL_MAILBOX_DIR": os.path.join(cls.tmp_storage, "local_mailbox"),
                "LOCAL_EMAIL_PREVIEW": True,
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
        p_res = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Platform Admin",
                "email": "platform@hospivexa.local",
                "password": "Strong@Password1!",
            },
        )
        self.assertEqual(p_res.status_code, 201)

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

    def _setup_hospital(self, name, email, phone, phone_number_id, app_secret):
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
        headers = {"Authorization": f"Bearer {reg.get_json()['access_token']}"}
        hid = reg.get_json()["hospital"]["id"]

        cfg = self.client.put(
            "/api/whatsapp/config",
            headers=headers,
            json={
                "waba_id": f"waba_{hid}",
                "phone_number_id": phone_number_id,
                "access_token": f"tok_{hid}_secret",
                "app_secret": app_secret,
                "webhook_verify_token": f"verify_{hid}",
            },
        )
        self.assertEqual(cfg.status_code, 200)
        return hid, headers

    def _post_inbound_webhook(self, phone_number_id, app_secret, from_phone, text_body, wamid):
        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "metadata": {"phone_number_id": phone_number_id},
                        "messages": [{
                            "id": wamid,
                            "from": from_phone,
                            "type": "text",
                            "text": {"body": text_body},
                        }],
                    }
                }]
            }],
        }
        raw = json.dumps(payload).encode("utf-8")
        return self.client.post(
            "/api/webhooks/whatsapp",
            data=raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": _sign(raw, app_secret)},
        )

    def test_subscription_defaults_stop_webhook_reoptin_and_cross_hospital_isolation(self):
        hid_a, h_a = self._setup_hospital("Sub Hosp A", "suba@hosp.local", "+919866600001", "PNID_A", "secret_a_123")
        hid_b, h_b = self._setup_hospital("Sub Hosp B", "subb@hosp.local", "+919866600002", "PNID_B", "secret_b_456")

        # 1. New contact defaults to 'unsubscribed'
        pa_default = self.client.post(
            "/api/patients",
            headers=h_a,
            json={"full_name": "Default Unsub", "phone_number": "+919911100001"},
        ).get_json()["patient"]
        self.assertEqual(pa_default["whatsapp_status"], "unsubscribed")
        self.assertFalse(pa_default["is_subscribed"])

        # Same phone number in Hospital A and Hospital B, both explicitly subscribed
        pa = self.client.post(
            "/api/patients",
            headers=h_a,
            json={"full_name": "Shared A", "phone_number": "+919911100002", "whatsapp_status": "subscribed"},
        ).get_json()["patient"]
        pb = self.client.post(
            "/api/patients",
            headers=h_b,
            json={"full_name": "Shared B", "phone_number": "+919911100002", "whatsapp_status": "subscribed"},
        ).get_json()["patient"]
        self.assertEqual(pa["whatsapp_status"], "subscribed")
        self.assertEqual(pb["whatsapp_status"], "subscribed")

        # Filter by whatsapp_status=unsubscribed / subscribed
        unsub_list = self.client.get("/api/patients?whatsapp_status=unsubscribed", headers=h_a).get_json()["patients"]
        self.assertEqual([p["id"] for p in unsub_list], [pa_default["id"]])

        # 2. Case-insensitive STOP webhook to Hospital A unsubscribes ONLY Hospital A's patient
        w_stop = self._post_inbound_webhook("PNID_A", "secret_a_123", "+919911100002", "StOp", "wamid.stop.1")
        self.assertEqual(w_stop.status_code, 200)
        self.assertEqual(w_stop.get_json()["routed_hospital_id"], hid_a)

        pa_after = self.client.get(f"/api/patients/{pa['id']}", headers=h_a).get_json()["patient"]
        pb_after = self.client.get(f"/api/patients/{pb['id']}", headers=h_b).get_json()["patient"]
        self.assertEqual(pa_after["whatsapp_status"], "unsubscribed")
        self.assertEqual(pb_after["whatsapp_status"], "subscribed")
        self.assertEqual(pa_after["consent_history"][0]["source"], "whatsapp_webhook")

        # 3. Ordinary message MUST NOT resubscribe the patient!
        w_hi = self._post_inbound_webhook("PNID_A", "secret_a_123", "+919911100002", "Hello, clinic hours?", "wamid.hi.1")
        self.assertEqual(w_hi.status_code, 200)
        pa_hi = self.client.get(f"/api/patients/{pa['id']}", headers=h_a).get_json()["patient"]
        self.assertEqual(pa_hi["whatsapp_status"], "unsubscribed")

        # 4. Explicit START webhook resubscribes cleanly
        w_start = self._post_inbound_webhook("PNID_A", "secret_a_123", "+919911100002", "START", "wamid.start.1")
        self.assertEqual(w_start.status_code, 200)
        pa_re = self.client.get(f"/api/patients/{pa['id']}", headers=h_a).get_json()["patient"]
        self.assertEqual(pa_re["whatsapp_status"], "subscribed")

        # 5. Unsubscribe keyword via webhook also works
        w_unsub = self._post_inbound_webhook("PNID_A", "secret_a_123", "+919911100002", "unsubscribe", "wamid.unsub.1")
        self.assertEqual(w_unsub.status_code, 200)
        self.assertEqual(
            self.client.get(f"/api/patients/{pa['id']}", headers=h_a).get_json()["patient"]["whatsapp_status"],
            "unsubscribed",
        )

    def test_campaign_eligibility_and_dispatch_time_recheck(self):
        _, h_a = self._setup_hospital("Dispatch Sub A", "dsub@hosp.local", "+919877700001", "PNID_D", "secret_d_123")
        p_sub = self.client.post(
            "/api/patients",
            headers=h_a,
            json={"full_name": "Will Stay Sub", "phone_number": "+919922200001", "whatsapp_status": "subscribed"},
        ).get_json()["patient"]
        p_later_unsub = self.client.post(
            "/api/patients",
            headers=h_a,
            json={"full_name": "Will Unsub Later", "phone_number": "+919922200002", "whatsapp_status": "subscribed"},
        ).get_json()["patient"]
        p_unsub = self.client.post(
            "/api/patients",
            headers=h_a,
            json={"full_name": "Already Unsub", "phone_number": "+919922200003"},
        ).get_json()["patient"]

        tpl = self.client.post(
            "/api/templates",
            headers=h_a,
            json={
                "name": "camp_reminder",
                "body_text": "Hello {{1}}, your health camp update.",
                "footer_text": "Reply STOP to opt out.",
                "approval_status": "APPROVED",
            },
        ).get_json()["template"]

        # Create campaign with 2 subscribed + 1 unsubscribed explicitly selected
        camp = self.client.post(
            "/api/campaigns",
            headers=h_a,
            json={
                "name": "Sub Recheck Campaign",
                "template_id": tpl["id"],
                "patient_ids": [p_sub["id"], p_later_unsub["id"], p_unsub["id"]],
            },
        )
        self.assertEqual(camp.status_code, 201, camp.get_json())
        cid = camp.get_json()["campaign"]["id"]

        # Preview shows exact eligible vs excluded counts
        prev = self.client.get(f"/api/campaigns/{cid}/preview", headers=h_a).get_json()
        self.assertEqual(prev["eligible_count"], 2)
        self.assertEqual(prev["excluded_count"], 1)

        # Approve, THEN unsubscribe p_later_unsub right before dispatch!
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/approve", headers=h_a).status_code, 200)
        self.assertEqual(
            self.client.patch(
                f"/api/patients/{p_later_unsub['id']}/consent",
                headers=h_a,
                json={"whatsapp_status": "unsubscribed"},
            ).status_code,
            200,
        )

        # Dispatch (simulated demo mode): ONLY p_sub receives message; both others skipped!
        disp = self.client.post(f"/api/campaigns/{cid}/send", headers=h_a)
        self.assertEqual(disp.status_code, 200, disp.get_json())
        c_final = disp.get_json()["campaign"]
        self.assertEqual(c_final["simulated_count"], 1)
        self.assertEqual(c_final["skipped_count"], 2)
        statuses = {r["patient_id"]: r["delivery_status"] for r in c_final["recipients"]}
        self.assertEqual(statuses[p_sub["id"]], "simulated")
        self.assertEqual(statuses[p_later_unsub["id"]], "skipped_opt_out")
        self.assertEqual(statuses[p_unsub["id"]], "skipped_opt_out")


if __name__ == "__main__":
    unittest.main()
