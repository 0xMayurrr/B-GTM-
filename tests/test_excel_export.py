"""Unit tests for the sales-ready Excel (.xlsx) export module."""
from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from app.excel_export import _whatsapp_url, build_leads_workbook  # noqa: E402


class ExcelExportTests(unittest.TestCase):
    def test_whatsapp_url_normalizes_indian_number(self):
        url = _whatsapp_url("98401 23456", "", "Hi team!")
        self.assertTrue(url.startswith("https://wa.me/919840123456?text="))

    def test_workbook_contains_cold_call_columns_and_summary(self):
        lead = SimpleNamespace(
            id=1,
            campaign_id="camp-1",
            company_name="Dexter Holidays",
            industry="Travel",
            area="Anna Nagar",
            city="Chennai",
            country="India",
            website="https://dexterholidays.com",
            domain="dexterholidays.com",
            public_email="info@dexterholidays.com",
            email_verification_status="valid",
            email_source_url="https://dexterholidays.com/contact",
            phone="095000 23997",
            whatsapp="",
            linkedin_url="https://linkedin.com/company/dexter",
            instagram_url="https://instagram.com/dexter",
            icp_score=79,
            score_evidence={
                "pain_point_report": {
                    "opportunity_status": "strong_opportunity",
                    "pain_point_evidence": {"gap_count": 5},
                    "solution_fit": {"label": "Strong"},
                    "buying_intent": {"label": "Unknown"},
                    "problem_discovered": ["Missing mobile viewport", "No WhatsApp link"],
                    "recommended_services": ["Website development", "SEO"],
                    "why_approach": "5 verified digital gaps.",
                    "opening_angle": "Looked at dexterholidays.com and noticed missing mobile viewport.",
                }
            },
        )
        drafts = {
            1: {
                "email": {"subject": "Quick idea for Dexter Holidays", "body": "Hi team..."},
                "linkedin": {"body": "Hi! Noticed a quick win on dexterholidays.com."},
            }
        }
        raw = build_leads_workbook([lead], drafts_by_lead=drafts, campaigns_by_id={})
        wb = load_workbook(io.BytesIO(raw))
        self.assertIn("Cold Call & Outreach", wb.sheetnames)
        self.assertIn("Summary", wb.sheetnames)
        ws = wb["Cold Call & Outreach"]
        self.assertEqual(ws.cell(row=2, column=1).value, "HOT")
        self.assertEqual(ws.cell(row=2, column=2).value, "Dexter Holidays")
        self.assertIn("Missing mobile viewport", ws.cell(row=2, column=19).value)
        self.assertIn("Quick idea for Dexter Holidays", ws.cell(row=2, column=23).value)
        self.assertIn("https://wa.me/", ws.cell(row=2, column=11).value)


if __name__ == "__main__":
    unittest.main(verbosity=2)
