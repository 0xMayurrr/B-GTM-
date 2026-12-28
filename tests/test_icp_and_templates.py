"""Tests for dynamic ICP-from-URL builder, discovery controls, and 3-step cold email templates."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from app.agents.outreach_personalisation import BANNED, _template  # noqa: E402
from app.icp_builder import _infer_icp_deterministic, _normalize_url  # noqa: E402


class IcpAndTemplatesTests(unittest.TestCase):
    def test_normalize_url(self):
        self.assertEqual(_normalize_url("buildicy.com"), "https://buildicy.com")
        self.assertEqual(_normalize_url("https://example.com/about"), "https://example.com/about")
        with self.assertRaises(ValueError):
            _normalize_url("not a url")

    def test_infer_icp_for_bakery(self):
        icp = _infer_icp_deterministic({
            "url": "https://sweetcrumbs.example",
            "domain": "sweetcrumbs.example",
            "title": "Sweet Crumbs Bakery & Cakes",
            "meta_description": "Custom cakes, pastries, and homebake desserts.",
            "headings": ["Artisan Cakes & Pastries"],
            "text_snippet": "Fresh homebake birthday cakes and coffee delivered daily.",
            "public_emails": ["orders@sweetcrumbs.example"],
        })
        self.assertEqual(icp["industry"], "Food & Bakery")
        self.assertIn("Homebakes & Bakeries", icp["suggested_niches"])
        self.assertEqual(icp["target_leads"], 50)
        self.assertFalse(icp["include_no_website"])
        self.assertIn("orders@sweetcrumbs.example", icp["public_emails_detected"])

    def test_three_step_cold_email_templates(self):
        settings = {"sender_identity": "hello@buildicy.com", "postal_address": "123 Business Bay, Dubai"}
        for step in (1, 2, 3):
            tpl = _template("initial" if step == 1 else "followup", settings, step=step)
            self.assertTrue(tpl["subject"].strip())
            body_low = tpl["body"].lower()
            self.assertIn("reply stop", body_low)
            for phrase in BANNED:
                self.assertNotIn(phrase, body_low)
        # Step 1 should be crisp and short (cold-email skill target).
        step1_words = len(_template("initial", settings, step=1)["body"].split())
        self.assertLessEqual(step1_words, 75)

    def test_build_icp_from_url_mocked_http(self):
        fake_resp = MagicMock()
        fake_resp.url = "https://acme-dental.example/"
        fake_resp.content = b"<html><head><title>Acme Dental Clinic</title></head><body><h1>Cosmetic Dentistry</h1><p>Email us at hello@acme-dental.example</p></body></html>"
        fake_resp.raise_for_status = MagicMock()
        with patch("app.icp_builder.requests.get", return_value=fake_resp):
            from app.icp_builder import build_icp_from_url

            res = build_icp_from_url("acme-dental.example")
        self.assertEqual(res["industry"], "Healthcare")
        self.assertIn("Dental Clinics", res["suggested_niches"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
