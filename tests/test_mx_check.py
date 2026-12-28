"""Unit tests for the free DNS/MX email-domain verifier."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.integrations import mx_check  # noqa: E402


class MxCheckTests(unittest.TestCase):
    def test_bad_syntax_and_disposable_rejected(self):
        self.assertEqual(mx_check.check_email_domain("not-an-email")["status"], "invalid")
        self.assertEqual(mx_check.check_email_domain("foo@mailinator.com")["status"], "invalid")
        self.assertEqual(mx_check.check_email_domain("foo@example.com")["status"], "invalid")

    def test_mx_record_found(self):
        fake = MagicMock()
        fake.stdout = "acme.ae MX preference = 10, mail exchanger = mail.acme.ae"
        with patch("app.integrations.mx_check.subprocess.run", return_value=fake):
            res = mx_check.check_email_domain("info@acme.ae")
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "valid_mx")

    def test_nxdomain_rejected(self):
        fake = MagicMock()
        fake.stdout = "*** Can't find dead-domain-xyz.ae: Non-existent domain"
        with patch("app.integrations.mx_check.subprocess.run", return_value=fake):
            res = mx_check.check_email_domain("info@dead-domain-xyz.ae")
        self.assertEqual(res["status"], "invalid")


if __name__ == "__main__":
    unittest.main(verbosity=2)
