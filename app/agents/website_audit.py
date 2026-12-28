"""Website Audit Agent — public homepage/contact-page evidence only."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

import audit_site

from ..model_router import generate_for_agent
from ..services import log_activity
from ..skill_loader import skill_prompt_for_agent
from .base import BaseAgent


class WebsiteAuditAgent(BaseAgent):
    name = "website-audit"

    def run(self, db: Session, lead: Any) -> dict[str, Any]:
        row = {
            "prospect_id": lead.prospect_id or f"LEAD-{lead.id}",
            "company_name": lead.company_name,
            "website": lead.website,
        }
        audit = audit_site.audit_one(row)
        summary = audit_site.summary_row(audit)
        findings = {
            "audit_status": audit.get("audit_status", ""),
            "http_status": audit.get("http_status", ""),
            "final_url": audit.get("final_url", ""),
            "title": audit.get("title", ""),
            "meta_description_length": len(audit.get("meta_description", "") or ""),
            "viewport": bool(audit.get("viewport")),
            "h1_count": audit.get("h1_count", 0),
            "json_ld_count": audit.get("json_ld_count", 0),
            "copyright_year": audit.get("copyright_year", ""),
            "cms_guess": audit.get("cms_guess", ""),
            "social": audit.get("social", {}),
            "whatsapp_links": audit.get("whatsapp_links", []),
            "emails_found": audit.get("emails_found", []),
            "phones_found": audit.get("phones_found", []),
            "contact_page_url": audit.get("contact_page_url", ""),
            "has_contact_form": bool(audit.get("has_contact_form")),
            "has_cta": bool(audit.get("has_cta")),
            "has_testimonials": bool(audit.get("has_testimonials")),
            "has_listings_signal": bool(audit.get("has_listings_signal")),
            "has_blog_or_news": bool(audit.get("has_blog_or_news")),
            "has_team_page_signal": bool(audit.get("has_team_page_signal")),
            "tracking": audit.get("tracking", []),
            "opportunity_flags": audit.get("opportunity_flags", []),
            "opportunity_notes": audit.get("opportunity_notes", []),
            "audited_at": audit.get("audited_at", ""),
        }
        flags = findings.get("opportunity_flags") or []
        if flags and lead.audit_status == "ok":
            prompt = (
                f"Summarize these observed website audit flags for {lead.company_name} in 1-2 short plain sentences. "
                f"Do not invent facts, numbers, or recommendations beyond these flags: {', '.join(flags[:12])}."
            )
            sys_prompt = "Summarize only observed website audit flags in 1-2 short plain sentences. Never invent facts."
            skills_ctx = skill_prompt_for_agent(self.name)
            if skills_ctx:
                sys_prompt += "\n\n" + skills_ctx
            routed = generate_for_agent(db, self.name, prompt, system=sys_prompt, campaign_id=lead.campaign_id)
            if routed.get("text"):
                findings["ai_summary"] = routed["text"][:500]
                findings["ai_model"] = routed.get("model", "")
        lead.audit_status = audit.get("audit_status", "")
        lead.audit_findings = {"raw": audit, "summary": summary, "findings": findings}
        if not lead.phone and audit.get("phones_found"):
            lead.phone = str(audit["phones_found"][0])[:80]
        if not lead.whatsapp and audit.get("whatsapp_links"):
            lead.whatsapp = str(audit["whatsapp_links"][0])[:120]
        for key, attr in (
            ("instagram", "instagram_url"),
            ("linkedin", "linkedin_url"),
            ("facebook", "facebook_url"),
            ("x", "x_url"),
        ):
            if not getattr(lead, attr) and (audit.get("social") or {}).get(key):
                setattr(lead, attr, (audit["social"][key] or [""])[0][:300])
        emails = [e for e in (audit.get("emails_found") or []) if "@" in e and "sentry" not in e]
        if not lead.public_email and emails:
            lead.public_email = emails[0][:200]
            lead.email_source_url = (audit.get("contact_page_url") or audit.get("final_url") or lead.website)[:400]
        elif not lead.public_email and lead.domain:
            # Free website scrape found nothing -> try Snov.io first, then Hunter.io last (conserves credits).
            from ..integrations import enrichment, hunter as hunter_api

            if enrichment.snov_configured():
                snov_hits = enrichment.snov_domain_emails(lead.domain, limit=2, timeout=8)
                if snov_hits:
                    lead.public_email = snov_hits[0]["email"][:200]
                    lead.email_source_url = snov_hits[0]["source_url"][:400]
                    notes = list(lead.research_notes or [])
                    notes.append("Email enriched via Snov.io.")
                    lead.research_notes = notes[-12:]
            if not lead.public_email and hunter_api.is_configured():
                hits, _err = hunter_api.domain_search(lead.domain, limit=2, timeout=8)
                if hits:
                    lead.public_email = hits[0]["email"][:200]
                    lead.email_source_url = hits[0]["source_url"][:400]
                    notes = list(lead.research_notes or [])
                    notes.append(f"Email enriched via Hunter.io (confidence {hits[0]['confidence']}%).")
                    lead.research_notes = notes[-12:]
        if lead.public_email and lead.email_verification_status in ("", "pending_no_provider"):
            from ..integrations import mx_check

            ver = mx_check.check_email_domain(lead.public_email)
            if ver.get("ok") and ver["status"] in ("invalid", "valid_mx", "valid_domain"):
                lead.email_verification_status = ver["status"]
        db.commit()
        log_activity(db, lead.campaign_id, "info", f"Audit {lead.company_name}: {lead.audit_status} ({len(findings['opportunity_flags'])} flags)")
        return findings
