"""Mock-data unit tests for the Pain-Point Research Report builder."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from app.pain_point_research import build_pain_point_report  # noqa: E402


class PainPointResearchTests(unittest.TestCase):
    def test_strong_opportunity_with_evidence_and_source_urls(self):
        lead = SimpleNamespace(
            company_name="Apex Bakehouse",
            website="https://apexbakehouse.example",
            domain="apexbakehouse.example",
            city="Dubai",
            audit_status="ok",
            source_urls=["https://apexbakehouse.example"],
            research_notes=["OpenCode signal (opencode/mimo-v2.6-flash-free): launching new branch in Marina"],
            audit_findings={
                "findings": {
                    "final_url": "https://apexbakehouse.example/",
                    "title": "Apex",
                    "copyright_year": "2021",
                    "opportunity_flags": [
                        "no_mobile_viewport",
                        "old_copyright_year",
                        "no_whatsapp_link",
                        "missing_meta_description",
                        "no_social_links",
                    ],
                },
                "raw": {"elapsed_ms": 950},
            },
        )
        r = build_pain_point_report(lead, icp_score=74)
        self.assertEqual(r["opportunity_status"], "strong_opportunity")
        self.assertEqual(r["icp_fit"]["score"], 74)
        self.assertEqual(r["pain_point_evidence"]["gap_count"], 5)
        self.assertEqual(r["solution_fit"]["label"], "Strong")
        self.assertEqual(r["buying_intent"]["label"], "Evidenced")
        self.assertIn("Website development", r["recommended_services"])
        self.assertIn("SEO", r["recommended_services"])
        self.assertIn("Social media management", r["recommended_services"])
        self.assertTrue(all(e["source_url"] == "https://apexbakehouse.example/" for e in r["supporting_evidence"]))
        self.assertIn("apexbakehouse.example", r["opening_angle"])

    def test_already_strong_website_excluded_no_invented_problems(self):
        lead = SimpleNamespace(
            company_name="Polished Brand Co",
            website="https://polished.example",
            domain="polished.example",
            city="Chennai",
            audit_status="ok",
            source_urls=["https://polished.example"],
            research_notes=[],
            audit_findings={"findings": {"final_url": "https://polished.example/", "opportunity_flags": []}, "raw": {}},
        )
        r = build_pain_point_report(lead, icp_score=70)
        self.assertEqual(r["opportunity_status"], "excluded_already_strong")
        self.assertEqual(r["pain_point_evidence"]["gap_count"], 0)
        self.assertEqual(r["buying_intent"]["label"], "Unknown (no verified signal yet)")
        self.assertEqual(r["problem_discovered"], [])
        self.assertEqual(r["opening_angle"], "")

    def test_unreachable_site_returns_pending_audit_honestly(self):
        lead = SimpleNamespace(
            company_name="Offline Shop",
            website="https://offline.example",
            domain="offline.example",
            city="Dubai",
            audit_status="unreachable",
            source_urls=["https://offline.example"],
            research_notes=[],
            audit_findings={"findings": {"opportunity_flags": []}, "raw": {}},
        )
        r = build_pain_point_report(lead, icp_score=15)
        self.assertEqual(r["opportunity_status"], "pending_audit")
        self.assertFalse(r["pain_point_evidence"]["verified"])
        self.assertEqual(r["problem_discovered"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
