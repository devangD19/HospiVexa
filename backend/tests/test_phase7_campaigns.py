"""Phase 7 tests: campaign engine reliability, eligibility preview, scheduling,
duplicate-schedule protection, concurrent FOR UPDATE SKIP LOCKED claiming, lease recovery,
pause/resume/cancel, retry-failed, ambiguous ReadTimeout handling, RBAC, and tenant isolation."""

from datetime import datetime, timedelta, timezone
import os
import threading
import unittest
from unittest.mock import MagicMock, patch
import requests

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
from services.scheduler_service import run_due_scheduled_campaigns
from services.whatsapp_service import send_template_message


class Phase7CampaignEngineTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_test_database()
        cls.app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "SECRET_KEY": "phase7-test-secret-key-at-least-32-chars",
                "CREDENTIALS_ENCRYPTION_KEY": "phase7-test-fernet-passphrase-for-suite",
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
            json={"full_name": "Plat", "email": "plat@p7.local", "password": "StrongPassword123!"},
        )
        self.platform_headers = {"Authorization": f"Bearer {plat.get_json()['access_token']}"}
        self.hid_a, self.headers_a = self._register_hospital("Nova Health", "a@p7.local", "9830001001")
        self.hid_b, self.headers_b = self._register_hospital("Orion Care", "b@p7.local", "9830001002")

        st = self.client.post(
            "/api/auth/register",
            headers=self.headers_a,
            json={"full_name": "Staff", "email": "staff@p7.local", "password": "StrongPassword123!", "role": "staff"},
        )
        self.headers_staff = {"Authorization": f"Bearer {st.get_json()['access_token']}"}

        self.tpl_a = self.client.post(
            "/api/templates",
            headers=self.headers_a,
            json={"name": "p7_reminder", "body_text": "Hello {{1}}", "approval_status": "APPROVED"},
        ).get_json()["template"]

    def _truncate_all(self):
        with db_cursor(commit=True) as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS = 0")
            for table in (
                "campaign_events",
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
        hid = reg.get_json()["hospital"]["id"]
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE admins SET email_verified = TRUE WHERE email = %s", (email,))
        return hid, {"Authorization": f"Bearer {reg.get_json()['access_token']}"}

    def _make_patient(self, headers, name, phone, consent="opted_in"):
        r = self.client.post(
            "/api/patients",
            headers=headers,
            json={"full_name": name, "phone_number": phone, "department": "General", "consent_status": consent},
        )
        self.assertEqual(r.status_code, 201, r.get_json())
        return r.get_json()["patient"]

    def _setup_connected_wa(self, headers, pnid="PNID_P7_A", waba="WABA_P7_A"):
        self.client.put(
            "/api/whatsapp/config",
            headers=headers,
            json={
                "waba_id": waba,
                "phone_number_id": pnid,
                "access_token": "TOK_P7",
                "app_secret": "SEC_P7",
                "webhook_verify_token": "VER_P7",
            },
        )
        phone_resp = MagicMock(status_code=200, content=b'{"id":"1"}')
        phone_resp.json.return_value = {"id": pnid, "verified_name": "Nova Health"}
        waba_resp = MagicMock(status_code=200, content=b'{"id":"2"}')
        waba_resp.json.return_value = {"id": waba, "name": "Nova WABA"}
        with patch("services.whatsapp_service.requests.get", side_effect=lambda url, **kw: waba_resp if waba in url else phone_resp):
            self.client.post("/api/whatsapp/config/validate", headers=headers)

    def test_eligibility_preview_crud_filters_archive_and_duplicate_schedule(self):
        p_ok = self._make_patient(self.headers_a, "Eligible One", "9831000001", "opted_in")
        p_unsub = self._make_patient(self.headers_a, "Unsub Two", "9831000002", "opted_out")
        p_pend = self._make_patient(self.headers_a, "Pending Three", "9831000003", "pending")
        p_arch = self._make_patient(self.headers_a, "Archived Four", "9831000004", "opted_in")
        self.client.delete(f"/api/patients/{p_arch['id']}", headers=self.headers_a)

        # Eligibility preview reports exact reasons
        prev = self.client.post(
            "/api/campaigns/preview-audience",
            headers=self.headers_a,
            json={"patient_ids": [p_ok["id"], p_unsub["id"], p_pend["id"], p_arch["id"]]},
        )
        self.assertEqual(prev.status_code, 200, prev.get_json())
        body = prev.get_json()
        self.assertEqual(body["total_selected"], 4)
        self.assertEqual(body["eligible_count"], 1)
        self.assertEqual(body["excluded_count"], 3)
        self.assertEqual(body["exclusion_reasons"]["unsubscribed"], 1)
        self.assertEqual(body["exclusion_reasons"]["pending_consent"], 1)
        self.assertEqual(body["exclusion_reasons"]["archived"], 1)

        # Past scheduled date MUST be rejected (400)
        past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        self.assertEqual(
            self.client.post(
                "/api/campaigns",
                headers=self.headers_a,
                json={"name": "Past Camp", "template_id": self.tpl_a["id"], "patient_ids": [p_ok["id"]], "scheduled_at": past},
            ).status_code,
            400,
        )

        # Future schedule succeeds
        future = (datetime.now(timezone.utc) + timedelta(hours=3)).replace(second=0, microsecond=0).isoformat()
        c1 = self.client.post(
            "/api/campaigns",
            headers=self.headers_a,
            json={
                "name": "Morning Reminder",
                "category": "Appointment Reminders",
                "template_id": self.tpl_a["id"],
                "patient_ids": [p_ok["id"], p_unsub["id"]],
                "scheduled_at": future,
                "scheduled_timezone": "Asia/Kolkata",
            },
        )
        self.assertEqual(c1.status_code, 201, c1.get_json())
        cid = c1.get_json()["campaign"]["id"]
        self.assertEqual(c1.get_json()["campaign"]["eligible_count"], 1)
        self.assertEqual(c1.get_json()["campaign"]["excluded_count"], 1)
        self.assertGreaterEqual(len(c1.get_json()["campaign"]["events"]), 1)

        # Duplicate schedule at the same time -> 409 Conflict!
        dup = self.client.post(
            "/api/campaigns",
            headers=self.headers_a,
            json={
                "name": "Morning Reminder",
                "template_id": self.tpl_a["id"],
                "patient_ids": [p_ok["id"]],
                "scheduled_at": future,
            },
        )
        self.assertEqual(dup.status_code, 409)

        # Filter by category & archive/restore
        cat_list = self.client.get("/api/campaigns?category=Appointment%20Reminders", headers=self.headers_a).get_json()["campaigns"]
        self.assertEqual(len(cat_list), 1)
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/archive", headers=self.headers_a).status_code, 200)
        self.assertEqual(len(self.client.get("/api/campaigns", headers=self.headers_a).get_json()["campaigns"]), 0)
        self.assertEqual(len(self.client.get("/api/campaigns?include_archived=true", headers=self.headers_a).get_json()["campaigns"]), 1)
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/restore", headers=self.headers_a).status_code, 200)

        # Approve -> cannot edit afterwards
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/approve", headers=self.headers_a).status_code, 200)
        self.assertEqual(self.client.put(f"/api/campaigns/{cid}", headers=self.headers_a, json={"name": "Nope"}).status_code, 400)

    def test_pre_dispatch_recheck_stop_archived_and_pause_resume_cancel(self):
        p1 = self._make_patient(self.headers_a, "Live Pat 1", "9832000001", "opted_in")
        p2 = self._make_patient(self.headers_a, "Stop Later", "9832000002", "opted_in")
        p3 = self._make_patient(self.headers_a, "Archive Later", "9832000003", "opted_in")
        self._setup_connected_wa(self.headers_a)

        camp = self.client.post(
            "/api/campaigns",
            headers=self.headers_a,
            json={"name": "Recheck Camp", "template_id": self.tpl_a["id"], "patient_ids": [p1["id"], p2["id"], p3["id"]]},
        ).get_json()["campaign"]
        cid = camp["id"]
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/approve", headers=self.headers_a).status_code, 200)

        # Pause blocks queue claims even when jobs are queued
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/pause", headers=self.headers_a).status_code, 200)
        with db_cursor(commit=True) as cur:
            enqueue_campaign_jobs(self.hid_a, cid)
        with self.app.app_context():
            self.assertEqual(claim_next_jobs(campaign_id=cid), [])

        # Resume -> then unsubscribe p2 and archive p3 BEFORE dispatch
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/resume", headers=self.headers_a).status_code, 200)
        self.client.patch(f"/api/patients/{p2['id']}/consent", headers=self.headers_a, json={"consent_status": "opted_out"})
        self.client.delete(f"/api/patients/{p3['id']}", headers=self.headers_a)

        sent_phones = []

        def fake_send(**kwargs):
            sent_phones.append(kwargs["to_phone"])
            return {"success": True, "message_id": "wamid.ONLY_P1", "payload": {}, "response": {"messages": [{"id": "wamid.ONLY_P1"}]}}

        with patch("services.dispatch_queue_service.send_template_message", side_effect=fake_send):
            res = self.client.post(f"/api/campaigns/{cid}/send", headers=self.headers_a)
            self.assertEqual(res.status_code, 200, res.get_json())
            final = res.get_json()["campaign"]

        # Only p1 received the send; p2 and p3 skipped!
        self.assertEqual(len(sent_phones), 1)
        self.assertIn("9832000001", sent_phones[0])
        self.assertEqual(final["sent_count"], 1)
        self.assertEqual(final["delivered_count"], 0)  # Sent != Delivered!
        self.assertEqual(final["delivery_rate"], 0.0)
        self.assertEqual(final["skipped_count"], 2)

        # Cancel on another campaign stops queued jobs & marks unsent recipients cancelled
        c2 = self.client.post(
            "/api/campaigns",
            headers=self.headers_a,
            json={"name": "Cancel Queue Camp", "template_id": self.tpl_a["id"], "patient_ids": [p1["id"]]},
        ).get_json()["campaign"]
        self.client.post(f"/api/campaigns/{c2['id']}/approve", headers=self.headers_a)
        enqueue_campaign_jobs(self.hid_a, c2["id"])
        cancelled = self.client.post(f"/api/campaigns/{c2['id']}/cancel", headers=self.headers_a).get_json()["campaign"]
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(cancelled["cancelled_count"], 1)
        with self.app.app_context():
            self.assertEqual(claim_next_jobs(campaign_id=c2["id"]), [])

    def test_ambiguous_read_timeout_does_not_blindly_retry(self):
        p = self._make_patient(self.headers_a, "Timeout Pat", "9833000001", "opted_in")
        self._setup_connected_wa(self.headers_a)

        # Unit check: ReadTimeout returns ambiguous=True after exactly 1 attempt (no retry loop!)
        with self.app.app_context(), patch("services.whatsapp_service.requests.post", side_effect=requests.ReadTimeout("slow")) as mock_post:
            res = send_template_message(
                to_phone=p["phone_number"],
                template_name="p7_reminder",
                language_code="en",
                hospital_id=self.hid_a,
                max_retries=3,
                backoff_seconds=0,
            )
            self.assertFalse(res["success"])
            self.assertTrue(res["ambiguous"])
            self.assertEqual(res["error_code"], "AMBIGUOUS_TIMEOUT")
            self.assertEqual(mock_post.call_count, 1)

        # Queue check: ambiguous outcome sets status='uncertain', never re-claimed!
        camp = self.client.post(
            "/api/campaigns",
            headers=self.headers_a,
            json={"name": "Ambiguous Camp", "template_id": self.tpl_a["id"], "patient_ids": [p["id"]]},
        ).get_json()["campaign"]
        self.client.post(f"/api/campaigns/{camp['id']}/approve", headers=self.headers_a)
        with patch(
            "services.dispatch_queue_service.send_template_message",
            return_value={
                "success": False,
                "permanent": False,
                "ambiguous": True,
                "error_code": "AMBIGUOUS_TIMEOUT",
                "error_message": "Read timeout waiting for Meta",
                "payload": {},
            },
        ):
            out = self.client.post(f"/api/campaigns/{camp['id']}/send", headers=self.headers_a).get_json()["campaign"]
        self.assertEqual(out["uncertain_count"], 1)
        self.assertEqual(out["status"], "failed")
        with self.app.app_context():
            self.assertEqual(claim_next_jobs(campaign_id=camp["id"]), [])

    def test_retry_failed_skips_unsubscribed_and_permanent_plus_concurrent_claiming(self):
        p1 = self._make_patient(self.headers_a, "Retry OK", "9834000001", "opted_in")
        p2 = self._make_patient(self.headers_a, "Retry Unsub", "9834000002", "opted_in")
        p3 = self._make_patient(self.headers_a, "Retry Perm", "9834000003", "opted_in")
        self._setup_connected_wa(self.headers_a)

        camp = self.client.post(
            "/api/campaigns",
            headers=self.headers_a,
            json={"name": "Retry Camp", "template_id": self.tpl_a["id"], "patient_ids": [p1["id"], p2["id"], p3["id"]]},
        ).get_json()["campaign"]
        cid = camp["id"]
        self.client.post(f"/api/campaigns/{cid}/approve", headers=self.headers_a)
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE campaigns SET status = 'running' WHERE id = %s", (cid,))
        enqueue_campaign_jobs(self.hid_a, cid, max_attempts=1)

        # Concurrent worker claim test: 2 threads claiming simultaneously get disjoint jobs
        claimed_ids = []
        lock = threading.Lock()

        def _claim_worker():
            with self.app.app_context():
                jobs = claim_next_jobs(batch_size=2, campaign_id=cid)
                with lock:
                    claimed_ids.extend(j["id"] for j in jobs)

        t1 = threading.Thread(target=_claim_worker)
        t2 = threading.Thread(target=_claim_worker)
        t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(len(claimed_ids), 3)
        self.assertEqual(len(set(claimed_ids)), 3)  # Zero duplicates!

        # Reset to queued to simulate failures (p1/p2 temp fail, p3 permanent fail)
        with db_cursor(commit=True) as cur:
            cur.execute("UPDATE dispatch_jobs SET status = 'queued', claim_token = NULL, locked_at = NULL, attempts = 0 WHERE campaign_id = %s", (cid,))

        def fail_send(**kwargs):
            if "9834000003" in kwargs["to_phone"]:
                return {"success": False, "permanent": True, "error_code": "100", "error_message": "Bad param", "payload": {}}
            return {"success": False, "permanent": False, "error_code": "503", "error_message": "Meta down", "payload": {}}

        with self.app.app_context(), patch("services.dispatch_queue_service.send_template_message", side_effect=fail_send):
            process_dispatch_queue(campaign_id=cid)

        # Unsubscribe p2 before retry
        self.client.patch(f"/api/patients/{p2['id']}/consent", headers=self.headers_a, json={"consent_status": "opted_out"})

        retry_res = self.client.post(f"/api/campaigns/{cid}/retry-failed", headers=self.headers_a)
        self.assertEqual(retry_res.status_code, 200, retry_res.get_json())
        self.assertEqual(retry_res.get_json()["retried_count"], 1)  # ONLY p1!
        self.assertEqual(retry_res.get_json()["skipped_unsubscribed_count"], 1)  # p2
        self.assertEqual(retry_res.get_json()["skipped_permanent_count"], 1)  # p3

        # Confirm zero duplicate dispatch_jobs rows exist
        with db_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM dispatch_jobs WHERE campaign_id = %s", (cid,))
            self.assertEqual(cur.fetchone()["cnt"], 3)

    def test_scheduled_execution_live_wa_gate_demo_honesty_rbac_and_isolation(self):
        p = self._make_patient(self.headers_a, "Sched Pat", "9835000001", "opted_in")
        camp = self.client.post(
            "/api/campaigns",
            headers=self.headers_a,
            json={"name": "Gate Camp", "template_id": self.tpl_a["id"], "patient_ids": [p["id"]]},
        ).get_json()["campaign"]
        cid = camp["id"]
        self.client.post(f"/api/campaigns/{cid}/approve", headers=self.headers_a)

        # Unverified hospital WA config MUST block live dispatch!
        self.client.put(
            "/api/whatsapp/config",
            headers=self.headers_a,
            json={"waba_id": "W1", "phone_number_id": "P1", "access_token": "T1"},
        )
        self.assertEqual(self.client.post(f"/api/campaigns/{cid}/send", headers=self.headers_a).status_code, 400)

        # DEMO mode runs honestly as 'simulated' (never 'sent' or 'delivered')
        self.app.config["SIMULATED_WHATSAPP_DISPATCH"] = True
        sim_res = self.client.post(f"/api/campaigns/{cid}/send", headers=self.headers_a)
        self.assertEqual(sim_res.status_code, 200, sim_res.get_json())
        self.assertEqual(sim_res.get_json()["campaign"]["simulated_count"], 1)
        self.assertEqual(sim_res.get_json()["campaign"]["sent_count"], 0)
        self.assertEqual(sim_res.get_json()["campaign"]["delivered_count"], 0)

        # Scheduled due campaign picked up by scheduler
        c_sched = self.client.post(
            "/api/campaigns",
            headers=self.headers_a,
            json={"name": "Auto Due", "template_id": self.tpl_a["id"], "patient_ids": [p["id"]]},
        ).get_json()["campaign"]
        self.client.post(f"/api/campaigns/{c_sched['id']}/approve", headers=self.headers_a)
        with db_cursor(commit=True) as cur:
            cur.execute(
                "UPDATE campaigns SET status = 'scheduled', scheduled_at = DATE_SUB(UTC_TIMESTAMP(), INTERVAL 2 MINUTE) WHERE id = %s",
                (c_sched["id"],),
            )
        with self.app.app_context():
            sched_out = run_due_scheduled_campaigns(hospital_id=self.hid_a)
        self.assertEqual(sched_out["processed_count"], 1)
        self.assertIn(c_sched["id"], sched_out["campaign_ids"])

        # RBAC: Hospital Staff & Platform Admin blocked from campaign management
        self.assertEqual(
            self.client.post("/api/campaigns", headers=self.headers_staff, json={"name": "Bad", "template_id": self.tpl_a["id"]}).status_code,
            403,
        )
        for path in ("pause", "resume", "cancel", "retry-failed", "archive"):
            self.assertEqual(self.client.post(f"/api/campaigns/{cid}/{path}", headers=self.headers_staff).status_code, 403)
        self.assertEqual(self.client.get("/api/campaigns", headers=self.platform_headers).status_code, 403)

        # Tenant isolation: Hospital B cannot pause/cancel/retry/archive Hospital A's campaign
        for path in ("pause", "resume", "cancel", "retry-failed", "archive"):
            self.assertEqual(self.client.post(f"/api/campaigns/{cid}/{path}", headers=self.headers_b).status_code, 404)


if __name__ == "__main__":
    unittest.main()
