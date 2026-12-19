import io
import unittest
from unittest.mock import patch

from app import create_app
from database.db import db_cursor


class HospitalCampaignAPITestCase(unittest.TestCase):
    """End-to-end API integration tests against MySQL."""

    @classmethod
    def setUpClass(cls):
        cls.app = create_app(start_scheduler=False)
        cls.app.config["TESTING"] = True
        cls.client = cls.app.test_client()

    def setUp(self):
        self.created_patient_ids = []
        self.created_template_ids = []
        self.created_campaign_ids = []
        self.test_email = "suite_admin@hospital.local"
        self._cleanup()

        resp = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Suite SuperAdmin",
                "email": self.test_email,
                "password": "StrongPassword123!",
            },
        )
        self.assertEqual(resp.status_code, 201, resp.get_json())
        self.token = resp.get_json()["access_token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def tearDown(self):
        self._cleanup()

    def _cleanup(self):
        with db_cursor(commit=True) as cur:
            for cid in self.created_campaign_ids:
                cur.execute("DELETE FROM message_logs WHERE campaign_id = %s", (cid,))
                cur.execute("DELETE FROM campaigns WHERE id = %s", (cid,))
            for pid in self.created_patient_ids:
                cur.execute("DELETE FROM message_logs WHERE patient_id = %s", (pid,))
                cur.execute("DELETE FROM patients WHERE id = %s", (pid,))
            for tid in self.created_template_ids:
                cur.execute("DELETE FROM whatsapp_templates WHERE id = %s", (tid,))
            cur.execute("DELETE FROM patients WHERE phone_number IN (%s, %s)", ("+919900112233", "+919900112244"))
            cur.execute("DELETE FROM admins WHERE email = %s", (self.test_email,))

    def test_health_and_info(self):
        h = self.client.get("/health")
        self.assertEqual(h.status_code, 200)
        self.assertEqual(h.get_json()["database"], "connected")

        info = self.client.get("/api/info")
        self.assertEqual(info.status_code, 200)
        self.assertIn("whatsapp_configured", info.get_json())

    def test_auth_protection_and_login(self):
        unauth = self.client.get("/api/patients")
        self.assertEqual(unauth.status_code, 401)

        bad_login = self.client.post(
            "/api/auth/login",
            json={"email": self.test_email, "password": "WrongPassword"},
        )
        self.assertEqual(bad_login.status_code, 401)

        me = self.client.get("/api/auth/me", headers=self.headers)
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.get_json()["admin"]["email"], self.test_email)

    def test_patients_csv_templates_campaigns_webhooks_and_analytics(self):
        # 1. Create opted-in and opted-out patients
        p1 = self.client.post(
            "/api/patients",
            headers=self.headers,
            json={
                "full_name": "Rohan Mehta",
                "phone_number": "9900112233",
                "department": "Cardiology",
                "consent_status": "opted_in",
            },
        )
        self.assertEqual(p1.status_code, 201)
        p1_id = p1.get_json()["patient"]["id"]
        self.created_patient_ids.append(p1_id)

        # 2. CSV import with 1 valid + 1 invalid row
        csv_bytes = (
            b"full_name,phone_number,department,consent_status\n"
            b"Meera Iyer,+919900112244,Pediatrics,opted_out\n"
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
        self.assertEqual(summary["inserted"], 1)
        self.assertEqual(summary["failed_count"], 1)

        # Look up inserted patient ID for cleanup
        plist = self.client.get("/api/patients?search=Meera", headers=self.headers).get_json()["patients"]
        p2_id = plist[0]["id"]
        self.created_patient_ids.append(p2_id)

        # 3. Create template
        tpl_res = self.client.post(
            "/api/templates",
            headers=self.headers,
            json={
                "name": "suite_appointment_msg",
                "category": "UTILITY",
                "body_text": "Hello {{1}}, reminder from {{2}}.",
                "approval_status": "APPROVED",
            },
        )
        self.assertEqual(tpl_res.status_code, 201)
        tpl_id = tpl_res.get_json()["template"]["id"]
        self.created_template_ids.append(tpl_id)

        # 4. Create campaign targeting both patients; opted-out patient must be skipped
        camp_res = self.client.post(
            "/api/campaigns",
            headers=self.headers,
            json={
                "name": "Suite Cardiology Reminder",
                "template_id": tpl_id,
                "patient_ids": [p1_id, p2_id],
                "scheduled_at": "2026-01-01T08:00:00",
                "template_variables": {
                    "1": "{{patient.full_name}}",
                    "2": "{{patient.department}}",
                },
            },
        )
        self.assertEqual(camp_res.status_code, 201)
        camp = camp_res.get_json()["campaign"]
        cid = camp["id"]
        self.created_campaign_ids.append(cid)
        self.assertEqual(camp["total_recipients"], 1)

        # 5. Dispatch via scheduler with mocked Cloud API response
        with patch(
            "services.campaign_service.send_template_message",
            return_value={
                "success": True,
                "message_id": "wamid.SUITE_001",
                "error_code": None,
                "error_message": None,
                "response": {"messages": [{"id": "wamid.SUITE_001"}]},
                "payload": {},
            },
        ):
            sched = self.client.post("/api/campaigns/run-scheduled", headers=self.headers)
            self.assertEqual(sched.status_code, 200)
            self.assertIn(cid, sched.get_json()["campaign_ids"])

        # 6. Simulate webhook delivery -> read + inbound STOP opt-out
        self.client.post(
            "/api/webhooks/whatsapp",
            json={
                "entry": [
                    {
                        "changes": [
                            {
                                "value": {
                                    "statuses": [
                                        {"id": "wamid.SUITE_001", "status": "delivered"},
                                        {"id": "wamid.SUITE_001", "status": "read"},
                                    ],
                                    "messages": [
                                        {
                                            "id": "wamid.INB_SUITE",
                                            "from": "919900112233",
                                            "text": {"body": "STOP"},
                                        }
                                    ],
                                }
                            }
                        ]
                    }
                ]
            },
        )

        # Verify opt-out took effect
        p1_after = self.client.get(f"/api/patients/{p1_id}", headers=self.headers).get_json()["patient"]
        self.assertEqual(p1_after["consent_status"], "opted_out")

        # 7. Verify analytics and CSV report export
        ov = self.client.get("/api/analytics/overview", headers=self.headers)
        self.assertEqual(ov.status_code, 200)
        self.assertGreaterEqual(ov.get_json()["totals"]["total_read"], 1)

        csv_export = self.client.get(f"/api/analytics/campaigns/{cid}/export", headers=self.headers)
        self.assertEqual(csv_export.status_code, 200)
        self.assertIn("wamid.SUITE_001", csv_export.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
