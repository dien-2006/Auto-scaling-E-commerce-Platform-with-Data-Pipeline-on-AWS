"""Offline email configuration tests; no network or database operations."""
import importlib.util
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "aws/prepare-email-dev.py"
SPEC = importlib.util.spec_from_file_location("prepare_email", SOURCE)
email = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(email)


class PrepareEmailTests(unittest.TestCase):
    def test_provider_switch_preserves_db_and_session_secrets(self):
        current = {"MARKETPLACE_DB_PASSWORD": "existing-db", "MARKETPLACE_JWT_SECRET": "existing-jwt",
                   "MARKETPLACE_PROXY_SECRET": "existing-proxy", "MARKETPLACE_OTP_SECRET": "existing-otp",
                   "MARKETPLACE_SMTP_PASSWORD": "obsolete", "MARKETPLACE_SMTP_USERNAME": "obsolete",
                   "MARKETPLACE_OTP_EMAIL_PROVIDER": "smtp"}
        source = {"MARKETPLACE_OTP_EMAIL_PROVIDER": "brevo", "MARKETPLACE_BREVO_API_KEY": "new-api-key",
                  "MARKETPLACE_OTP_FROM_EMAIL": "sender@example.com", "AWS_SECRET_ACCESS_KEY": "do-not-copy"}
        result = email.merge_email(current, source)
        for key in ("MARKETPLACE_DB_PASSWORD", "MARKETPLACE_JWT_SECRET", "MARKETPLACE_PROXY_SECRET", "MARKETPLACE_OTP_SECRET"):
            self.assertEqual(result[key], current[key])
        self.assertEqual(result["MARKETPLACE_OTP_EMAIL_PROVIDER"], "brevo")
        self.assertEqual(result["MARKETPLACE_BREVO_API_KEY"], "new-api-key")
        self.assertNotIn("MARKETPLACE_SMTP_PASSWORD", result)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", result)
        self.assertEqual(current["MARKETPLACE_OTP_EMAIL_PROVIDER"], "smtp")


if __name__ == "__main__":
    unittest.main()
