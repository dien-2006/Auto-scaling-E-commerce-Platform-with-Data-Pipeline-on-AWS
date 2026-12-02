"""Offline transport doubles: no AWS, web traffic, database or email."""
import importlib.util
import json
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "aws/check-auth-dev.py"
SPEC = importlib.util.spec_from_file_location("auth_probe", SOURCE)
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)
TOKEN = "1234567890." + "a" * 48 + "." + "b" * 64


class AuthProbeTests(unittest.TestCase):
    def test_malformed_error_code_is_not_exposed_or_used_as_a_set_key(self):
        for code in ({"private": "content"}, ["private"], None):
            self.assertEqual(probe.response_code(503, {"error": {"code": code}}), "HTTP_503")

    def test_probe_never_sends_real_credentials_or_valid_otp_request_and_hides_token(self):
        calls = []
        def request(method, path, payload=None, token=None):
            calls.append((method, path, payload))
            if path.endswith("otp-options"):
                return 200, {"enabled": True, "email": True, "sms": False}
            if path.endswith("csrf"):
                return 200, {"data": {"csrf_token": TOKEN}}
            self.assertEqual(token, TOKEN)
            self.assertEqual(payload.get("email", payload.get("target")), "not-an-email")
            self.assertNotIn("@", json.dumps(payload))
            return 422, {"error": {"code": "VALIDATION_ERROR"}}
        report = probe.check_auth(request, lambda token: token == TOKEN)
        self.assertTrue(report["passed"])
        self.assertEqual(len(calls), 5)
        self.assertNotIn(TOKEN, json.dumps(report))

    def test_missing_csrf_cookie_stops_before_any_post(self):
        calls = []
        def request(method, path, *args):
            calls.append(method)
            return (200, {"data": {"csrf_token": TOKEN}}) if path.endswith("csrf") else (
                200, {"enabled": True, "email": True, "sms": False})
        report = probe.check_auth(request, lambda token: False)
        self.assertFalse(report["passed"])
        self.assertEqual(calls, ["GET", "GET"])

    def test_proxy_failure_is_visible_but_unknown_server_content_is_not_printed(self):
        def request(method, path, *args):
            if path.endswith("csrf"):
                return 200, {"data": {"csrf_token": TOKEN}}
            if method == "POST":
                return 503, {"error": {"code": "PROXY_NOT_CONFIGURED", "message": "private content"}}
            return 503, {"error": {"code": "private content"}}
        report = probe.check_auth(request, lambda token: True)
        self.assertFalse(report["passed"])
        self.assertIn("PROXY_NOT_CONFIGURED", json.dumps(report))
        self.assertNotIn("private content", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
