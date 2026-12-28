"""Unit tests for free Direct SMTP integration (no real emails sent)."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.integrations import smtp  # noqa: E402


class SmtpIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._env = {
            k: os.environ.get(k)
            for k in ("SMTP_HOST", "SMTP_PORT", "SMTP_SECURITY", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM", "SMTP_USE_TLS")
        }
        for k in self._env:
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_unconfigured_fails_closed(self):
        self.assertFalse(smtp.is_configured())
        ok, msg = smtp.check_auth()
        self.assertFalse(ok)
        self.assertIn("missing", msg.lower())
        with self.assertRaises(RuntimeError):
            smtp.send_email("lead@example.com", "Test", "Body")

    def test_send_email_plain_text_only(self):
        os.environ["SMTP_HOST"] = "smtp.example.com"
        os.environ["SMTP_PORT"] = "587"
        os.environ["SMTP_SECURITY"] = "STARTTLS"
        os.environ["SMTP_USERNAME"] = "hello@buildicy.com"
        os.environ["SMTP_PASSWORD"] = "test-app-password"
        os.environ["SMTP_FROM"] = "hello@buildicy.com"
        os.environ["SMTP_USE_TLS"] = "true"

        fake_server = MagicMock()
        with patch("app.integrations.smtp.smtplib.SMTP", return_value=fake_server):
            res = smtp.send_email("lead@example.com", "Hello", "Plain text body")
        self.assertTrue(res["sent"])
        self.assertEqual(res["transport"], "smtp")
        fake_server.starttls.assert_called_once()
        fake_server.login.assert_called_once()
        sent_msg = fake_server.send_message.call_args[0][0]
        self.assertEqual(sent_msg.get_content_type(), "text/plain")
        self.assertEqual(sent_msg["To"], "lead@example.com")
        fake_server.quit.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
