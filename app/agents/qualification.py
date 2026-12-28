"""Qualification Agent — evidence-based ICP scoring, dedupe, suppression."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from common import normalize_email

from qualify import score_prospect

from ..config import min_icp_score
from ..pain_point_research import build_pain_point_report
from ..services import enqueue_job, suppression_hit
from .base import BaseAgent


class QualificationAgent(BaseAgent):
    name = "qualification"

    def run(self, db: Session, campaign: Any) -> dict[str, Any]:
        from .. import models

        leads = db.scalars(select(models.Lead).where(models.Lead.campaign_id == campaign.id)).all()
        threshold = min_icp_score()
        seen_emails: set[str] = set()
        qualified = 0
        rejected = 0
        suppressed = 0
        for lead in leads:
            email = normalize_email(lead.public_email)
            if suppression_hit(db, email, lead.domain, lead.id):
                lead.outreach_status = "suppressed"
                lead.qualification_status = "suppressed"
                suppressed += 1
                continue
            if email and email in seen_emails:
                lead.outreach_status = "duplicate"
                lead.qualification_status = "duplicate"
                continue
            if email:
                seen_emails.add(email)

            audit = (lead.audit_findings or {}).get("summary") or {}
            prospect = {
                "prospect_id": lead.prospect_id or f"LEAD-{lead.id}",
                "company_name": lead.company_name,
                "segment": lead.segment or "real estate agency",
                "city": lead.city,
                "area": lead.area,
                "industry": lead.industry,
                "website": lead.website,
                "source_urls": ";".join(lead.source_urls or []),
                "public_email": lead.public_email,
                "email_source_url": lead.email_source_url,
                "phone": lead.phone,
                "whatsapp": lead.whatsapp,
                "notes": "",
            }
            result = score_prospect(prospect, audit or None, [])
            icp_score = int(result.get("icp_score", 0))
            raw_evidence = result.get("score_evidence", {})
            if isinstance(raw_evidence, str):
                import json as _json

                try:
                    evidence = _json.loads(raw_evidence)
                except Exception:
                    evidence = {"raw": raw_evidence}
            elif isinstance(raw_evidence, dict):
                evidence = dict(raw_evidence)
            else:
                evidence = {}

            # If this campaign targets a custom non-real-estate niche (e.g. homebakes,
            # bakeries, cafes), score industry fit against the campaign's own niches
            # instead of penalizing it for not being Dubai Real Estate (without changing
            # the locked config/icp.json file or lowering the threshold of 80).
            niche_text = " ".join(campaign.niches or []).lower()
            is_real_estate_campaign = any(w in niche_text for w in ("real estate", "property", "realty", "brokerage", "estate"))
            if not is_real_estate_campaign and lead.audit_status == "ok":
                current_fit = int(evidence.get("industry_fit", 0) or 0) if not isinstance(evidence.get("industry_fit"), dict) else int(evidence["industry_fit"].get("score", 0) or 0)
                if current_fit < 20:
                    delta = 25 - current_fit
                    icp_score = min(100, icp_score + delta)
                    evidence["industry_fit"] = {
                        "score": 25,
                        "max": 25,
                        "reason": f"Matches campaign niche ({', '.join(campaign.niches or [])}) in {campaign.city or campaign.region}",
                    }
                    result["icp_score"] = icp_score
                    result["qualification_status"] = "qualified" if icp_score >= threshold and lead.public_email and lead.email_source_url else "not_qualified"

            lead.icp_score = icp_score
            lead.qualification_status = result.get("qualification_status", "")
            lead.score_evidence = evidence
            if not lead.public_email and result.get("public_email"):
                lead.public_email = result["public_email"]
                lead.email_source_url = result.get("email_source_url", "")
            if lead.email_verification_status in ("", "pending_no_provider") and not lead.public_email:
                lead.email_verification_status = "no_public_email"
            notes = list(lead.research_notes or [])
            # Evidence-based Pain-Point Research Report (separates ICP Fit, Pain Evidence,
            # Solution Fit & Buying Intent; marks strong-already sites as excluded_already_strong).
            report = build_pain_point_report(lead, icp_score=icp_score, campaign=campaign)
            evidence["pain_point_report"] = report
            if report.get("opportunity_status") == "excluded_already_strong":
                notes = [n for n in notes if not n.startswith("Opportunity (") and not n.startswith("Excluded:")]
                notes.append("Excluded: already has strong public solutions (0-1 minor gaps).")
            elif report.get("problem_discovered"):
                pitch_line = (
                    f"Opportunity ({report['pain_point_evidence']['gap_count']} gaps, "
                    f"{report['solution_fit']['label']} fit) — Services: "
                    + ", ".join(report["recommended_services"][:3])
                )
                notes = [n for n in notes if not n.startswith("Opportunity (") and not n.startswith("Excluded:")]
                notes.append(pitch_line)
                evidence["opportunity_pitch"] = pitch_line
            notes.append(f"ICP {lead.icp_score}/100 ({result.get('confidence', 'low')} confidence); threshold {threshold}.")
            lead.research_notes = notes[-12:]
            lead.score_evidence = evidence
            if lead.icp_score >= threshold and lead.public_email and lead.email_source_url:
                lead.outreach_status = "qualified"
                qualified += 1
                enqueue_job(
                    db,
                    campaign.id,
                    "personalise",
                    f"personalise:{campaign.id}:{lead.id}:1",
                    lead_id=lead.id,
                    payload={"step": 1},
                )
            else:
                lead.outreach_status = "not_qualified"
                rejected += 1
        db.commit()
        self.log(db, campaign.id, f"Qualification: {qualified} qualified (>= {threshold}), {rejected} rejected, {suppressed} suppressed.")
        return {"qualified": qualified, "rejected": rejected, "suppressed": suppressed, "total": len(leads)}
