"""Unit tests for the multi-business 5-Paid-Client Mission Tracker & Sales Pipeline."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from app.mission import apply_pipeline_transition, compute_mission_report, infer_pipeline_stage  # noqa: E402


class MissionTests(unittest.TestCase):
    def _lead(self, lid, cid, score=75, opp="strong_opportunity"):
        return SimpleNamespace(
            id=lid,
            campaign_id=cid,
            company_name=f"Biz {lid}",
            icp_score=score,
            audit_status="ok",
            outreach_status="discovered",
            reply_status="",
            contact_eligibility_status="pending_human_review",
            email_verification_status="pending_no_provider",
            last_contact_at=None,
            score_evidence={"pain_point_report": {"opportunity_status": opp}},
        )

    def test_pipeline_transitions_and_revenue_strictness(self):
        lead = self._lead(1, "c1")
        self.assertEqual(infer_pipeline_stage(lead), "researched")

        apply_pipeline_transition(lead, "interested", "Replied 1 to email")
        apply_pipeline_transition(lead, "meeting", "Booked 10-min call")
        camp = SimpleNamespace(id="c1", name="Test Camp", package="Growth", niches=["SaaS"], region="Dubai", status="running", icp_criteria={"business_name": "Acme SaaS", "industry": "SaaS"})
        # A meeting MUST NOT count as a paid client!
        m1 = compute_mission_report([camp], [lead], target_clients=5)
        self.assertEqual(m1["actual_paid_clients"], 0)
        self.assertEqual(m1["meetings_booked"], 1)
        self.assertEqual(m1["revenue_collected_usd"], 0.0)

        apply_pipeline_transition(lead, "won", "Invoice paid", deal_value_usd=699, revenue_collected_usd=699)
        m2 = compute_mission_report([camp], [lead], target_clients=5)
        self.assertEqual(m2["actual_paid_clients"], 1)
        self.assertEqual(m2["remaining_clients"], 4)
        self.assertEqual(m2["revenue_collected_usd"], 699.0)
        self.assertEqual(m2["best_performing"]["product"], "Acme SaaS")
        self.assertEqual(len(lead.score_evidence["pipeline"]["history"]), 3)

    def test_invalid_stage_rejected(self):
        lead = self._lead(2, "c1")
        with self.assertRaises(ValueError):
            apply_pipeline_transition(lead, "fake_stage")


if __name__ == "__main__":
    unittest.main(verbosity=2)
