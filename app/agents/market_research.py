"""Market Research Agent — target customer profile from campaign settings."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..model_router import generate_for_agent
from ..skill_loader import skill_prompt_for_agent
from .base import BaseAgent


class MarketResearchAgent(BaseAgent):
    name = "market-researcher"

    def run(self, db: Session, campaign: Any) -> dict[str, Any]:
        profile = {
            "region": campaign.region,
            "country": campaign.country,
            "city": campaign.city,
            "niches": campaign.niches or [],
            "industry": "Real Estate" if "real estate" in " ".join(campaign.niches or []).lower() else (campaign.icp_criteria or {}).get("industry", ""),
            "min_icp_score": (campaign.icp_criteria or {}).get("min_icp_score", 80),
            "source": "campaign_configuration",
            "ai_assisted": False,
            "ai_model": "",
            "notes": [
                "Target profile derived from editable campaign configuration; no market statistics are invented.",
                "ONEBOX package pricing and unconfirmed inclusions are read from locked config/packages.json.",
            ],
        }
        prompt = (
            f"Develop a concise B2B target customer profile for ONEBOX by BUILDICY in {campaign.region}, "
            f"targeting {', '.join(campaign.niches or [])}. Use only general knowledge; do not invent "
            "statistics, named prospects, testimonials, or package inclusions. Return 3 short bullets."
        )
        sys_prompt = "You are a precise B2B market research analyst. Never invent statistics, prospects, or results."
        skills_ctx = skill_prompt_for_agent(self.name)
        if skills_ctx:
            sys_prompt += "\n\nFollow these marketing skill principles:\n" + skills_ctx
        routed = generate_for_agent(db, self.name, prompt, system=sys_prompt, campaign_id=campaign.id)
        if routed.get("text"):
            profile["ai_summary"] = routed["text"][:1200]
            profile["ai_assisted"] = True
            profile["ai_model"] = routed.get("model", "")
            profile["ai_used_fallback"] = bool(routed.get("used_fallback"))
        self.log(db, campaign.id, f"Target profile prepared for {campaign.region} / {', '.join(campaign.niches or [])} (AI={profile['ai_assisted']}, model={profile['ai_model'] or 'deterministic'}).")
        return profile
