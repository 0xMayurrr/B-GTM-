"""Outreach Personalisation Agent — approved templates + verified facts only."""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import PACKAGES, POLICY, PROJECT_ROOT
from ..model_router import generate_for_agent
from ..services import enqueue_job, log_activity, runtime_settings, validate_campaign_approval
from .base import BaseAgent

ALLOWED_URLS = {"https://buildicy.com", "https://portfolio.buildicy.com"}
FLAG_PHRASES = {
    "no_whatsapp_link": "no quick WhatsApp chat link",
    "no_mobile_viewport": "mobile viewport issues",
    "missing_meta_description": "a missing Google meta description",
    "missing_title": "a missing page title",
    "no_social_links": "no social links on the homepage",
    "no_blog_or_news": "no fresh updates/blog section",
    "no_testimonials_observed": "no customer reviews on the homepage",
    "no_clear_cta": "no clear enquiry button above the fold",
    "no_structured_data": "missing search structured data",
}
BANNED = ("guarantee", "case study", "we doubled", "proven results", "trusted by", "100%", "i hope this email finds you well", "leverage", "synergy", "best-in-class")


def _load_skill_rules() -> str:
    """Load concise writing rules from installed `cold-email`, `copywriting` & `sales-enablement` skills."""
    from ..skill_loader import skill_prompt_for_agent

    return skill_prompt_for_agent("outreach-personalisation", max_total_chars=1200)


def _skill_subject_and_obs(lead: Any) -> tuple[str, str]:
    """Build a lowercase, colleague-style subject (3-7 words) and concrete Line 1 observation."""
    findings = (lead.audit_findings or {}).get("findings") or {}
    flags = [str(f) for f in (findings.get("opportunity_flags") or [])]
    dom = (lead.domain or lead.company_name or "").lower().removeprefix("www.")
    year = str(findings.get("copyright_year") or "").strip()
    title = str(findings.get("title") or "").strip()[:48]

    if "no_mobile_viewport" in flags:
        return (
            f"{dom} on mobile",
            f"Opened {dom} on mobile sizing and noticed there's no viewport meta tag, so phone visitors get a cramped layout.",
        )
    if "old_copyright_year" in flags and year:
        return (
            f"{dom} still shows {year}",
            f"Noticed {dom}'s footer still says © {year}. Small thing, but first-time buyers in {lead.city or 'your area'} often judge freshness by it.",
        )
    if "no_whatsapp_link" in flags:
        return (
            f"whatsapp enquiries on {dom}",
            f"Checked {dom} and didn't spot a WhatsApp chat link — most buyers in {lead.city or 'your area'} tap WhatsApp before filling a form.",
        )
    if "missing_meta_description" in flags:
        return (
            f"{dom} google search snippet",
            f"Looked at {dom} and the Google meta description is blank, so Google picks random text instead of your pitch.",
        )
    if "no_social_links" in flags:
        return (
            f"instagram link on {dom}",
            f"Visited {dom} and didn't see Instagram or social links on the homepage — hard for visitors to check your recent work.",
        )
    if "no_visible_email_or_form" in flags:
        return (
            f"enquiry flow on {dom}",
            f"Checked {dom}'s homepage and didn't see an email or enquiry form above the fold, which can quietly leak ready buyers.",
        )
    if "missing_h1" in flags:
        return (
            f"{dom} homepage heading",
            f"Took a quick look at {dom} and there's no primary H1 heading on the homepage, which weakens local Google rankings.",
        )
    if title:
        return (
            f"quick note on {dom}",
            f'Saw "{title}" on {dom} and spotted a couple of small conversion fixes worth flagging.',
        )
    return (
        f"quick note on {dom}",
        f"How are you turning website visitors from {dom} into enquiries right now?",
    )


def _template(kind: str, settings: dict[str, Any], step: int = 1, campaign: Any = None, lead: Any = None) -> dict[str, str]:
    """Cold-email sequence following `.claude/skills/cold-email/SKILL.md` strictly:

    - Step 1 (Day 0): 35-55 words, lowercase 3-7 word subject, real site observation,
      zero vendor fluff, numbered 1/2/3 low-friction ask.
    - Step 2 (Day 4): 25-45 words, new angle + single verified proof (`portfolio.buildicy.com`).
    - Step 3 (Day 9): 1-sentence numbered breakup.
    """
    sender = str(settings.get("sender_identity") or "hello@buildicy.com").strip()
    postal_raw = str(settings.get("postal_address") or "[POSTAL ADDRESS]").strip()
    postal = "[POSTAL ADDRESS]" if postal_raw.lower() == sender.lower() else postal_raw

    criteria = (getattr(campaign, "icp_criteria", None) or {}) if campaign else {}
    domain = str(criteria.get("domain") or "").strip().lower()
    is_custom_business = bool(domain and "buildicy.com" not in domain)
    brand = str(criteria.get("business_name") or (domain if is_custom_business else "BUILDICY")).strip()
    offer_line = (
        f"We handle {criteria.get('industry', 'growth')} ({domain})."
        if is_custom_business
        else "Live examples of our work: https://portfolio.buildicy.com"
    )

    if lead is not None:
        subject, obs_line = _skill_subject_and_obs(lead)
    else:
        subject, obs_line = (
            "quick note on {{website}}",
            "Looked at {{website}} and noticed {{gap}}.",
        )

    if step == 3:
        return {
            "subject": subject,
            "body": (
                "Won't keep nudging you on this.\n\n"
                "Easiest to reply with a number:\n"
                "1. Send the 2 quick fixes when you have a minute\n"
                "2. Check back in a few months\n"
                "3. Not a fit right now\n\n"
                f"{brand} — {sender} — {postal}\n"
                "To stop emails, reply STOP."
            ),
        }
    if step == 2 or kind == "followup":
        return {
            "subject": subject,
            "body": (
                "Different angle — if fixing {{website}} yourself isn't a priority right now, "
                f"{offer_line}\n\n"
                "Want me to send a 3-bullet teardown for {{company}}? Reply yes and I'll send it over.\n\n"
                f"{brand} — {sender} — {postal}\n"
                "To stop emails, reply STOP."
            ),
        }
    return {
        "subject": subject,
        "body": (
            f"{obs_line}\n\n"
            "Easiest to just reply with a number:\n"
            "1. Send the 2 quick fixes I spotted\n"
            "2. Open to a quick 10-min chat\n"
            "3. Not a priority right now\n\n"
            f"{brand} — {sender} — {postal}\n"
            "To stop emails, reply STOP."
        ),
    }


class OutreachPersonalisationAgent(BaseAgent):
    name = "outreach-personalisation"

    def _approved_templates(self, db: Session, campaign: Any) -> list[dict[str, Any]]:
        appraisal = validate_campaign_approval(db, campaign.id)
        if appraisal.get("valid"):
            from common import read_json

            path = __import__("pathlib").Path(appraisal.get("record_path") or "")
            record = read_json(path, default={}) if path.exists() else {}
            templates = record.get("approved_email_templates") or []
            if isinstance(templates, list) and templates:
                return templates
        return campaign.approved_templates or []

    def run(self, db: Session, lead: Any, step: int = 1) -> dict[str, Any]:
        from .. import models

        campaign = db.get(models.Campaign, lead.campaign_id)
        settings = runtime_settings(db)
        approved = self._approved_templates(db, campaign)
        kind = "initial" if step == 1 else "followup"
        chosen = next((t for t in approved if t.get("step", 1) == step), None)
        if not chosen and approved:
            chosen = approved[0]
        base = chosen if isinstance(chosen, dict) and chosen.get("subject") and chosen.get("body") else _template(kind, settings, step=step, campaign=campaign, lead=lead)

        findings = (lead.audit_findings or {}).get("findings") or {}
        flags = findings.get("opportunity_flags") or []
        gap = next((FLAG_PHRASES[f] for f in flags if f in FLAG_PHRASES), "a few digital-presence gaps")
        facts = {
            "company": lead.company_name,
            "website": lead.website or lead.domain,
            "city": lead.city,
            "gap": gap,
            "sender": settings.get("sender_identity") or "hello@buildicy.com",
            "postal": settings.get("postal_address") or "[POSTAL ADDRESS]",
            "package": campaign.package if campaign else "Growth",
            "setup": PACKAGES.get("packages", {}).get("Growth", {}).get("setup_usd", ""),
            "monthly": PACKAGES.get("packages", {}).get("Growth", {}).get("monthly_usd", ""),
        }

        def fill(text: str) -> str:
            out = text
            for k, v in facts.items():
                out = out.replace("{{" + k + "}}", str(v or ""))
            return out

        subject = fill(str(base.get("subject", "")))
        body = fill(str(base.get("body", "")))
        ai_used = False
        ai_model = ""
        ai_used_fallback = False
        if settings.get("ai_provider") != "none":
            prompt = (
                "Rewrite the following draft email to be concise and natural, keeping every fact identical. "
                "Do NOT add claims, results, testimonials, package inclusions, URLs, or numbers. "
                "Keep the opt-out line and postal placeholder.\n\n"
                f"Subject: {subject}\n\n{body}"
            )

            def _validate_draft(candidate: str) -> bool:
                urls = set(re.findall(r"https?://[^\s)]+", candidate))
                low = candidate.lower()
                return (
                    urls.issubset(ALLOWED_URLS)
                    and not any(b in low for b in BANNED)
                    and "reply stop" in low
                    and "{{" not in candidate
                )

            routed = generate_for_agent(
                db,
                self.name,
                prompt,
                system=(
                    "You are a sharp B2B cold-email writer. Keep emails under 60 words, peer-to-peer, "
                    "no AI fluff, never invent facts/URLs/results. Follow these principles:\n"
                    + _load_skill_rules()
                ),
                validator=_validate_draft,
                campaign_id=lead.campaign_id,
            )
            rewritten = routed.get("text")
            if rewritten:
                lines = rewritten.splitlines()
                if lines and lines[0].lower().startswith("subject:"):
                    subject = lines[0].split(":", 1)[1].strip()
                    body = "\n".join(lines[1:]).strip()
                else:
                    body = rewritten
                ai_used = True
                ai_model = routed.get("model", "")
                ai_used_fallback = bool(routed.get("used_fallback"))
            elif routed.get("attempts"):
                self.log(db, lead.campaign_id, f"AI personalisation unavailable or rejected for {lead.company_name}; deterministic draft used.", "warning")

        idem = f"draft:{lead.campaign_id}:{lead.id}:{step}"
        existing = db.scalar(select(models.EmailEvent.id).where(models.EmailEvent.idempotency_key == idem))
        if existing:
            return {"idempotency_key": idem, "created": False, "subject": subject}
        db.add(models.EmailEvent(
            campaign_id=lead.campaign_id,
            lead_id=lead.id,
            event_type="draft_created",
            step=step,
            subject=subject[:300],
            body_preview=body[:2000],
            idempotency_key=idem,
            payload={"body": body, "ai_used": ai_used, "ai_model": ai_model, "ai_used_fallback": ai_used_fallback, "mode": settings.get("mode", "mock"), "approved_source": "signed_approval" if approved else "template_draft"},
        ))
        lead.outreach_status = "drafted"
        db.commit()
        enqueue_job(
            db,
            lead.campaign_id,
            "send",
            f"send:{lead.campaign_id}:{lead.id}:{step}",
            lead_id=lead.id,
            payload={"step": step, "subject": subject, "body": body},
        )
        return {"idempotency_key": idem, "created": True, "subject": subject, "ai_used": ai_used}

    def generate_linkedin_note(self, db: Session, lead: Any) -> dict[str, Any]:
        """Create a short peer-to-peer LinkedIn connection note (<= 280 chars)."""
        from .. import models

        campaign = db.get(models.Campaign, lead.campaign_id)
        criteria = (getattr(campaign, "icp_criteria", None) or {}) if campaign else {}
        domain = str(criteria.get("domain") or "").strip().lower()
        is_custom = bool(domain and "buildicy.com" not in domain)
        brand = str(criteria.get("business_name") or (domain if is_custom else "BUILDICY")).strip()

        findings = (lead.audit_findings or {}).get("findings") or {}
        flags = findings.get("opportunity_flags") or []
        gap = next((FLAG_PHRASES[f] for f in flags if f in FLAG_PHRASES), "a few quick digital wins")
        city = lead.city or (campaign.city if campaign else "") or "your area"

        note = (
            f"Hi! Came across {lead.company_name} in {city} and noticed {gap} on your site. "
            f"I'm with {brand} — happy to share 2 quick ideas if useful. No pitch, just thought I'd connect."
        )[:280]

        idem = f"linkedin:{lead.campaign_id}:{lead.id}:1"
        existing = db.scalar(select(models.EmailEvent.id).where(models.EmailEvent.idempotency_key == idem))
        if existing:
            return {"idempotency_key": idem, "created": False, "note": note}
        db.add(models.EmailEvent(
            campaign_id=lead.campaign_id,
            lead_id=lead.id,
            event_type="linkedin_draft_created",
            step=1,
            subject=f"LinkedIn note — {lead.company_name}"[:300],
            body_preview=note,
            idempotency_key=idem,
            payload={"channel": "linkedin", "body": note, "brand": brand, "char_count": len(note)},
        ))
        db.commit()
        return {"idempotency_key": idem, "created": True, "note": note, "char_count": len(note)}
