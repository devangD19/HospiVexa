"""Unit tests for config hardening, WhatsApp payloads, retries, CSV safety, and webhook rules."""

import unittest
from unittest.mock import MagicMock, patch

import requests

from app import create_app
from config.settings import Config
from services.analytics_service import compute_rate, sanitize_csv_cell
from services.campaign_service import parse_scheduled_datetime
from services.template_service import extract_template_variable_counts
from services.webhook_service import should_apply_status_transition
from services.whatsapp_service import build_template_payload, send_template_message, verify_webhook_signature


class SecurityAndUnitTestCase(unittest.TestCase):
    def test_production_config_rejects_insecure_settings(self):
        with self.assertRaises(RuntimeError):
            Config.validate_runtime_config({
                "FLASK_ENV": "production",
                "DEBUG": True,
                "SECRET_KEY": "short",
                "JWT_SECRET_KEY": "short",
                "CORS_ORIGINS": ["https://hospivexa.example"],
            })

    def test_cors_wildcard_rejected(self):
        with self.assertRaises(ValueError):
            Config.validate_runtime_config({
                "FLASK_ENV": "development",
                "CORS_ORIGINS": ["*"],
            })

    def test_header_and_body_template_variables_payload(self):
        h_cnt, b_cnt, total = extract_template_variable_counts(
            body_text="Hello {{1}}, your visit is in {{2}}.",
            header_text="Reminder for {{1}}",
        )
        self.assertEqual((h_cnt, b_cnt, total), (1, 2, 3))

        payload = build_template_payload(
            to_phone="+919876543210",
            template_name="appt_reminder",
            language_code="en",
            header_parameters=["Aarav"],
            body_parameters=["Aarav", "Cardiology"],
        )
        components = payload["template"]["components"]
        self.assertEqual(len(components), 2)
        self.assertEqual(components[0]["type"], "header")
        self.assertEqual(components[0]["parameters"][0]["text"], "Aarav")
        self.assertEqual(components[1]["type"], "body")
        self.assertEqual(len(components[1]["parameters"]), 2)

    def test_send_template_message_retries_transient_503(self):
        app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "WHATSAPP_PHONE_NUMBER_ID": "12345",
                "WHATSAPP_ACCESS_TOKEN": "fake-token",
                "CAMPAIGN_DISPATCH_MAX_RETRIES": 2,
                "CAMPAIGN_DISPATCH_BACKOFF_SECONDS": 0.0,
            },
        )
        resp_503 = MagicMock(status_code=503, content=b'{"error":{"message":"Temp down"}}')
        resp_503.json.return_value = {"error": {"code": 503, "message": "Temp down"}}
        resp_200 = MagicMock(status_code=200, content=b'{"messages":[{"id":"wamid.RETRY_OK"}]}')
        resp_200.json.return_value = {"messages": [{"id": "wamid.RETRY_OK"}]}

        with app.app_context(), patch("services.whatsapp_service.requests.post", side_effect=[resp_503, resp_200]) as mock_post:
            res = send_template_message("+919876543210", "hello_tpl", "en", ["Aarav"])
            self.assertTrue(res["success"])
            self.assertEqual(res["message_id"], "wamid.RETRY_OK")
            self.assertEqual(res["attempts"], 2)
            self.assertEqual(mock_post.call_count, 2)

    def test_send_template_message_no_retry_on_400(self):
        app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "WHATSAPP_PHONE_NUMBER_ID": "12345",
                "WHATSAPP_ACCESS_TOKEN": "fake-token",
                "CAMPAIGN_DISPATCH_MAX_RETRIES": 2,
                "CAMPAIGN_DISPATCH_BACKOFF_SECONDS": 0.0,
            },
        )
        resp_400 = MagicMock(status_code=400, content=b'{"error":{"code":100,"message":"Bad param"}}')
        resp_400.json.return_value = {"error": {"code": 100, "message": "Bad param"}}

        with app.app_context(), patch("services.whatsapp_service.requests.post", return_value=resp_400) as mock_post:
            res = send_template_message("+919876543210", "hello_tpl", "en", ["Aarav"])
            self.assertFalse(res["success"])
            self.assertEqual(res["attempts"], 1)
            self.assertEqual(mock_post.call_count, 1)

    def test_send_template_message_network_error_exhausts_retries(self):
        app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "WHATSAPP_PHONE_NUMBER_ID": "12345",
                "WHATSAPP_ACCESS_TOKEN": "fake-token",
                "CAMPAIGN_DISPATCH_MAX_RETRIES": 1,
                "CAMPAIGN_DISPATCH_BACKOFF_SECONDS": 0.0,
            },
        )
        with app.app_context(), patch(
            "services.whatsapp_service.requests.post",
            side_effect=requests.ConnectionError("boom"),
        ) as mock_post:
            res = send_template_message("+919876543210", "hello_tpl", "en")
            self.assertFalse(res["success"])
            self.assertEqual(res["error_code"], "NETWORK_ERROR")
            self.assertEqual(mock_post.call_count, 2)

    def test_webhook_signature_fail_closed_by_default(self):
        app = create_app(
            start_scheduler=False,
            config_overrides={
                "TESTING": True,
                "FLASK_ENV": "development",
                "WHATSAPP_APP_SECRET": "",
                "ALLOW_UNSIGNED_WEBHOOKS": False,
            },
        )
        with app.app_context():
            self.assertFalse(verify_webhook_signature(b"{}", None))

    def test_webhook_status_ordering_rules(self):
        self.assertTrue(should_apply_status_transition("pending", "sent"))
        self.assertTrue(should_apply_status_transition("sent", "delivered"))
        self.assertTrue(should_apply_status_transition("delivered", "read"))
        self.assertTrue(should_apply_status_transition("sent", "failed"))
        # Must NEVER downgrade read/delivered to failed or sent
        self.assertFalse(should_apply_status_transition("read", "failed"))
        self.assertFalse(should_apply_status_transition("delivered", "failed"))
        self.assertFalse(should_apply_status_transition("read", "delivered"))
        # Failed must not be overwritten by late sent, but can recover on delivered/read
        self.assertFalse(should_apply_status_transition("failed", "sent"))
        self.assertTrue(should_apply_status_transition("failed", "delivered"))
        self.assertTrue(should_apply_status_transition("failed", "read"))

    def test_csv_formula_injection_sanitization(self):
        self.assertEqual(sanitize_csv_cell("=SUM(A1:A2)"), "'=SUM(A1:A2)")
        self.assertEqual(sanitize_csv_cell("@cmd|' /C calc'!A0"), "'@cmd|' /C calc'!A0")
        self.assertEqual(sanitize_csv_cell("+1+1"), "'+1+1")
        self.assertEqual(sanitize_csv_cell("-2+3"), "'-2+3")
        # Valid E.164 phone numbers stay intact
        self.assertEqual(sanitize_csv_cell("+919876543210"), "+919876543210")
        self.assertEqual(sanitize_csv_cell("Aarav Sharma"), "Aarav Sharma")

    def test_rate_clamping_and_utc_schedule_parsing(self):
        self.assertEqual(compute_rate(5, 4), 100.0)
        self.assertEqual(compute_rate(0, 0), 0.0)
        # +05:30 converted to naive UTC
        dt = parse_scheduled_datetime("2026-12-20T10:30:00+05:30")
        self.assertEqual((dt.year, dt.month, dt.day, dt.hour, dt.minute), (2026, 12, 20, 5, 0))

    def test_health_endpoint_does_not_leak_exception_details(self):
        app = create_app(start_scheduler=False, config_overrides={"TESTING": True})
        client = app.test_client()
        with patch("routes.system_routes.get_db_connection", side_effect=RuntimeError("password=SUPERSECRET")):
            resp = client.get("/health")
            self.assertEqual(resp.status_code, 503)
            body = resp.get_data(as_text=True)
            self.assertNotIn("SUPERSECRET", body)
            self.assertEqual(resp.get_json()["database"], "unavailable")


if __name__ == "__main__":
    unittest.main()
