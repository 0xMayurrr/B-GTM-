"""End-to-end workflow tests (mock mode only; no real sending)."""
from __future__ import annotations

import atexit
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

_TMP_DIR = tempfile.mkdtemp(prefix="onebox-test-")
os.environ["ONEBOX_DATABASE_URL"] = "sqlite:///" + str(Path(_TMP_DIR) / "test.db")
os.environ["ONEBOX_CRM_DIR"] = str(Path(_TMP_DIR) / "crm")
Path(os.environ["ONEBOX_CRM_DIR"]).mkdir(parents=True, exist_ok=True)
os.environ["ONEBOX_SESSION_SECRET"] = "test-session-secret-not-for-production"
os.environ["ONEBOX_ADMIN_PASSWORD"] = "test-admin-password"
os.environ.pop("INSTANTLY_API_KEY", None)
os.environ.pop("GOOGLE_MAPS_API_KEY", None)
os.environ.pop("APPROVAL_SIGNING_KEY", None)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.agents.campaign_tracking import CampaignTrackingAgent  # noqa: E402
from app.auth import create_token  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.db import engine as _test_engine  # noqa: E402

atexit.register(lambda: (_test_engine.dispose(), __import__("shutil").rmtree(_TMP_DIR, ignore_errors=True)))
from app.models import Campaign, EmailEvent, Job, Lead, Suppression  # noqa: E402
from app.orchestrator import run_next_job  # noqa: E402
from app.services import (  # noqa: E402
    campaign_metrics,
    enqueue_job,
    evaluate_send_gate,
    runtime_settings,
    save_settings,
    set_emergency_stop,
    validate_campaign_approval,
)


def fake_audit(row):
    return {
        "prospect_id": row.get("prospect_id", ""),
        "company_name": row.get("company_name", ""),
        "website": row.get("website", ""),
        "domain": "test-domain.example",
        "source_url": row.get("website", ""),
        "audited_at": "2026-12-26T00:00:00Z",
        "audit_status": "ok",
        "http_status": 200,
        "final_url": row.get("website", ""),
        "https": False,
        "ssl_valid": True,
        "elapsed_ms": 320,
        "page_bytes": 12000,
        "error": "",
        "contact_page_url": (row.get("website", "") or "").rstrip("/") + "/contact",
        "contact_page_status": 200,
        "contact_page_emails": ["hello@test-domain.example"],
        "opportunity_flags": ["no_https", "no_mobile_viewport", "missing_meta_description", "old_copyright_year", "no_whatsapp_link", "no_blog_or_news", "no_social_links", "no_testimonials_observed", "no_structured_data"],
        "opportunity_notes": ["Test fixture audit; no real company data"],
        "title": "Test Real Estate Agency Dubai",
        "meta_description": "",
        "meta_robots": "",
        "viewport": "",
        "canonical": "",
        "lang": "en",
        "h1_count": 1,
        "h1_texts": ["Dubai Property"],
        "h2_count": 2,
        "images_count": 4,
        "images_missing_alt": 0,
        "scripts_count": 3,
        "json_ld_count": 0,
        "social": {},
        "whatsapp_links": [],
        "tel_links": ["tel:+97140000000"],
        "mailto_links": ["mailto:hello@test-domain.example"],
        "emails_found": ["hello@test-domain.example"],
        "phones_found": ["+97140000000"],
        "has_contact_form": True,
        "has_blog_or_news": False,
        "has_cta": True,
        "cta_texts": ["Contact"],
        "has_testimonials": False,
        "has_team_page_signal": True,
        "has_listings_signal": True,
        "portal_links": [],
        "copyright_year": "2022",
        "cms_guess": "WordPress",
        "tracking": [],
        "links_count": 20,
    }


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.client = TestClient(app)
        cls.token = create_token("admin")
        cls.headers = {"Authorization": "Bearer " + cls.token}

    def setUp(self):
        with SessionLocal() as db:
            set_emergency_stop(db, False)
            save_settings(db, {"mode": "mock", "ai_provider": "none", "discovery_max_results": 5})
            for model in (EmailEvent, Job, Lead, Suppression):
                for row in db.scalars(select(model)).all():
                    db.delete(row)
            c = db.get(Campaign, "mission-001")
            c.status = "draft"
            c.last_error = ""
            db.commit()

    def test_auth_and_policy_caps(self):
        self.assertEqual(self.client.get("/api/dashboard").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/login", json={"password": "wrong"}).status_code, 401)
        ok = self.client.post("/api/auth/login", json={"password": "test-admin-password"})
        self.assertEqual(ok.status_code, 200)
        self.assertIn("token", ok.json())
        bad_limit = self.client.post(
            "/api/campaigns",
            headers=self.headers,
            json={"id": "over-limit", "name": "Over limit", "daily_limit": 99},
        )
        self.assertEqual(bad_limit.status_code, 422)
        bad_mode = self.client.put("/api/settings", headers=self.headers, json={"mode": "unrestricted"})
        self.assertEqual(bad_mode.status_code, 422)

    def test_mock_pipeline_and_idempotency(self):
        started = self.client.post("/api/campaigns/mission-001/start", headers=self.headers)
        self.assertEqual(started.status_code, 200, started.text)
        self.assertEqual(started.json()["status"], "running")
        self.assertEqual(started.json()["mode"], "mock")

        with patch("audit_site.audit_one", side_effect=fake_audit):
            for _ in range(120):
                with SessionLocal() as db:
                    if not run_next_job(db, "test-worker"):
                        break

        with SessionLocal() as db:
            leads = db.scalars(select(Lead)).all()
            self.assertGreater(len(leads), 0)
            events = db.scalars(select(EmailEvent)).all()
            self.assertTrue(any(e.event_type == "draft_created" for e in events))
            m = campaign_metrics(db, "mission-001")
            self.assertEqual(m["emails_sent"], 0)
            self.assertEqual(m["mock_sends"], 0)
            self.assertGreater(m["drafts_prepared"], 0)
            self.assertEqual(validate_campaign_approval(db, "mission-001")["valid"], False)

        # Human verification via API triggers a send job; idempotency blocks duplicates.
        with SessionLocal() as db:
            lead = db.scalars(select(Lead).where(Lead.campaign_id == "mission-001")).first()
            lead_id = lead.id
        patched = self.client.patch(
            f"/api/leads/{lead_id}",
            headers=self.headers,
            json={
                "contact_eligibility_status": "eligible",
                "email_verification_status": "valid",
                "consent_basis": "human_confirmed_b2b",
            },
        )
        self.assertEqual(patched.status_code, 200)
        with SessionLocal() as db:
            self.assertTrue(run_next_job(db, "test-worker"))
            m1 = campaign_metrics(db, "mission-001")
            self.assertEqual(m1["mock_sends"], 1)
            self.assertEqual(m1["emails_sent"], 0)
            lead = db.get(Lead, lead_id)
            enqueue_job(db, "mission-001", "send", f"send-dup:{lead.campaign_id}:{lead.id}:1", lead_id=lead.id, payload={"step": 1})
            # Different job key, same EmailEvent idempotency key → no duplicate send.
            self.assertTrue(run_next_job(db, "test-worker"))
            self.assertEqual(campaign_metrics(db, "mission-001")["mock_sends"], 1)

    def test_suppression_and_webhooks(self):
        with SessionLocal() as db:
            db.add(Lead(
                dedupe_key="optout.example", campaign_id="mission-001", company_name="Optout Agency",
                website="https://optout.example", domain="optout.example", city="Dubai", country="UAE",
                industry="Real Estate", public_email="stop@optout.example", email_source_url="https://optout.example/contact",
                source_urls=["https://optout.example"], icp_score=95, outreach_status="sent",
            ))
            db.commit()
            lead = db.scalar(select(Lead).where(Lead.dedupe_key == "optout.example"))
            c = db.get(Campaign, "mission-001")
            c.status = "running"
            db.commit()
            allowed, reasons = evaluate_send_gate(db, c, lead, 1)
            self.assertFalse(allowed)
            self.assertIn("lawful_basis_unconfirmed", reasons)

            tracker = CampaignTrackingAgent()
            first = tracker.process_event(db, "mission-001", "opt_out", {"email": "stop@optout.example"}, "evt-optout-1")
            second = tracker.process_event(db, "mission-001", "opt_out", {"email": "stop@optout.example"}, "evt-optout-1")
            self.assertTrue(first["processed"])
            self.assertFalse(second["processed"])
            self.assertTrue(db.scalar(select(Suppression.id).where(Suppression.email_or_domain == "stop@optout.example")))
            allowed2, reasons2 = evaluate_send_gate(db, c, lead, 2)
            self.assertFalse(allowed2)
            self.assertIn("suppressed", reasons2)

    def test_emergency_stop_and_live_blocked(self):
        with SessionLocal() as db:
            c = db.get(Campaign, "mission-001")
            c.status = "running"
            db.commit()
            set_emergency_stop(db, True)
            c = db.get(Campaign, "mission-001")
            self.assertEqual(c.status, "stopped")
            save_settings(db, {"mode": "live"})
        r = self.client.post("/api/campaigns/mission-001/start", headers=self.headers)
        self.assertEqual(r.status_code, 409)
        self.assertIn("emergency", str(r.json()).lower())
        with SessionLocal() as db:
            set_emergency_stop(db, False)
        r2 = self.client.post("/api/campaigns/mission-001/start", headers=self.headers)
        self.assertEqual(r2.status_code, 409)
        errors = " ".join(r2.json().get("errors", []))
        self.assertIn("APPROVAL_SIGNING_KEY", errors)
        with SessionLocal() as db:
            self.assertEqual(db.scalar(select(Job).where(Job.campaign_id == "mission-001", Job.job_type == "discover")), None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
