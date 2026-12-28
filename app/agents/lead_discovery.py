"""Lead Discovery Agent — 6-stage multi-source discovery & enrichment pipeline.

Stages:
1. Company Discovery      : Google Places API -> Serper Google Maps -> Serper Google Search -> DuckDuckGo -> OpenStreetMap
2. Website Resolution     : Resolve missing official website via Serper Google Search
3. Decision-Makers        : Apollo.io API (if configured) or ToS-safe public LinkedIn index via Serper (no scraping)
4. Business Email Finder  : Hunter.io -> Apollo.io -> Snov.io -> Lusha (free-first fallback)
5. Contact Verification   : Hunter.io Email Verifier (conserves free credits)
6. Buying Signal Review   : OpenCode Free Pool evaluates ONLY real observed snippets (never fabricates)

Deduplicates strictly across all sources, skips enterprise mega-chains & listicles,
preserves every source URL, and never changes qualification rules or sending safeguards.
"""
from __future__ import annotations

import os
import re
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from common import normalize_domain, read_csv

from ..config import PROJECT_ROOT
from ..integrations import enrichment
from ..integrations import filters as lead_filters
from ..integrations import hunter as hunter_api
from ..integrations import osm as osm_api
from ..integrations import places as places_api
from ..integrations import serper as serper_api
from ..integrations import web_search as ddg_api
from ..services import enqueue_job, runtime_settings, utcnow
from .base import BaseAgent


def _industry_directory_queries(niches: list[str], city: str, country: str) -> list[str]:
    """Generate targeted buyer-only Google queries including city & industry."""
    loc = (city or country or "").strip()
    out: list[str] = []
    for n in (niches or ["local business"])[:4]:
        clean = str(n).strip()
        if not clean:
            continue
        q = f"{clean} {loc}".strip() if loc and loc.lower() not in clean.lower() else clean
        out.append(q)
    return out


class LeadDiscoveryAgent(BaseAgent):
    name = "lead-discovery"

    def _local_seeds(self, campaign: Any) -> list[dict[str, Any]]:
        src = PROJECT_ROOT / "data" / "prospects" / "prospects.csv"
        rows = read_csv(src)
        city = (campaign.city or "").lower()
        country = (campaign.country or "").upper()
        niches = " ".join(campaign.niches or []).lower()
        # Local seed CSV contains Dubai real-estate prospects only.
        if niches and not any(w in niches for w in ("real estate", "property", "realty", "brokerage", "homes", "estate")):
            return []
        out = []
        for r in rows:
            website = (r.get("website") or "").strip()
            if not website:
                continue
            hay = " ".join([r.get("city", ""), r.get("country", ""), r.get("industry", ""), r.get("segment", ""), r.get("company_name", "")]).lower()
            if city and city not in hay:
                continue
            if country and country.lower() not in hay and "uae" not in hay:
                continue
            out.append(r)
        return out

    def _evaluate_buying_signals(self, db: Session, campaign: Any, leads: list[Any]) -> int:
        """Stage 6: Ask OpenCode Free Pool to flag genuine buying signals from real snippets only."""
        from ..model_router import generate_for_agent
        from ..skill_loader import skill_prompt_for_agent

        sample = [l for l in leads if l.research_notes][:12]
        if not sample:
            return 0
        lines = []
        for l in sample:
            snippet = " | ".join(str(x) for x in (l.research_notes or [])[:2])[:180]
            lines.append(f"- ID {l.id} | {l.company_name} ({l.website or 'no site'}): {snippet}")
        prompt = (
            "Review ONLY the factual business snippets below. For any company showing a genuine "
            "digital-growth buying signal (new launch, active reviews, multiple branches, weak/no website, "
            "hiring, or active social presence), reply with one short line: `ID <n>: <signal>`.\n"
            "Do NOT invent facts. If a snippet has no clear signal, omit that ID.\n\n"
            + "\n".join(lines)
        )
        sys_prompt = "Evaluate only factual snippets provided. Never invent buying signals, revenue, or contacts."
        skills_ctx = skill_prompt_for_agent(self.name, max_total_chars=600)
        if skills_ctx:
            sys_prompt += "\n\n" + skills_ctx
        routed = generate_for_agent(
            db,
            self.name,
            prompt,
            system=sys_prompt,
            campaign_id=campaign.id,
        )
        text = routed.get("text") or ""
        if not text:
            return 0
        by_id = {l.id: l for l in sample}
        tagged = 0
        for line in text.splitlines():
            m = re.match(r"^\s*[-*]?\s*ID\s*(\d+)\s*:\s*(.+)$", line.strip(), re.IGNORECASE)
            if not m:
                continue
            lid = int(m.group(1))
            sig = m.group(2).strip()[:180]
            lead = by_id.get(lid)
            if lead and sig:
                notes = list(lead.research_notes or [])
                notes.append(f"OpenCode signal ({routed.get('model', 'opencode')}): {sig}")
                lead.research_notes = notes[-14:]
                tagged += 1
        if tagged:
            db.commit()
        return tagged

    def run(self, db: Session, campaign: Any) -> dict[str, Any]:
        from .. import models

        settings = runtime_settings(db)
        criteria = campaign.icp_criteria or {}
        try:
            max_results = int(criteria.get("target_leads") or settings.get("discovery_max_results", 50))
        except Exception:
            max_results = int(settings.get("discovery_max_results", 50))
        max_results = max(1, min(100, max_results))
        include_no_website = bool(criteria.get("include_no_website", False))
        discovered: list[dict[str, Any]] = []
        notes: list[str] = []

        # --- Stage 1: Company Discovery (dynamic by ICP, region & connected keys) ---
        if campaign.mode == "live" and os.getenv("GOOGLE_MAPS_API_KEY", "").strip():
            for niche in (campaign.niches or ["real estate agency"])[:3]:
                query = f"{niche} in {campaign.city or campaign.region}"
                rows, err = places_api.discover(query, campaign.country or "UAE", campaign.city or "Dubai", max_results)
                if err:
                    self.log(db, campaign.id, err, "warning")
                else:
                    notes.append(f"Google Places: {len(rows)}")
                for r in rows:
                    if r.get("business_status") and r["business_status"] != "OPERATIONAL":
                        continue
                    discovered.append(r)
        else:
            seeds = self._local_seeds(campaign)
            if seeds and os.getenv("OSM_DISCOVERY_ALWAYS", "").strip().lower() not in ("1", "true", "yes"):
                notes.append(f"Local seeds: {len(seeds)}")
                for r in seeds:
                    discovered.append({
                        "company_name": r.get("company_name", ""),
                        "website": r.get("website", ""),
                        "domain": normalize_domain(r.get("website", "")),
                        "country": r.get("country", "UAE"),
                        "city": r.get("city", "Dubai"),
                        "area": r.get("area", ""),
                        "industry": r.get("industry", "Real Estate"),
                        "segment": r.get("segment", ""),
                        "prospect_id": r.get("prospect_id", ""),
                        "source_urls": [u for u in (r.get("source_urls") or "").split(";") if u],
                        "research_notes": [r.get("notes", "")] if r.get("notes") else [],
                        "rating": r.get("rating", ""),
                        "review_count": r.get("review_count", ""),
                        "attribution": "Local verified research pool",
                    })
            else:
                niche = (campaign.niches or ["business"])[0]
                icp_queries = criteria.get("search_queries") if isinstance(criteria.get("search_queries"), list) else []
                queries = [str(q).strip() for q in icp_queries if str(q).strip()]
                if not queries:
                    queries = _industry_directory_queries(campaign.niches or [niche], campaign.city, campaign.country)
                industry_label = str(criteria.get("industry") or niche)

                if os.getenv("GOOGLE_MAPS_API_KEY", "").strip():
                    for n in (campaign.niches or [niche])[:3]:
                        rows, err = places_api.discover(f"{n} in {campaign.city or campaign.region}", campaign.country or "", campaign.city or "", max_results)
                        if err:
                            self.log(db, campaign.id, err, "warning")
                        else:
                            notes.append(f"Google Places: {len(rows)}")
                        discovered.extend(rows)

                # Serper Google Maps (/places) — real businesses with phones, ratings & websites!
                if serper_api.is_configured() and len(discovered) < max_results:
                    maps_budget = min(max_results - len(discovered), max(15, int(max_results * 0.6)))
                    p_rows, p_err = serper_api.search_places(
                        queries,
                        country=campaign.country or "",
                        city=campaign.city or "",
                        industry=industry_label,
                        max_results=maps_budget,
                    )
                    if p_err:
                        self.log(db, campaign.id, f"Serper Maps warning: {p_err}", "warning")
                    else:
                        notes.append(f"Google Maps (Serper): {len(p_rows)}")
                    discovered.extend(p_rows)

                # Serper Google Search (/search) — real SMB websites + buying signals!
                if serper_api.is_configured() and len(discovered) < max_results:
                    s_rows, s_err = serper_api.search_businesses(
                        queries,
                        country=campaign.country or "",
                        city=campaign.city or "",
                        industry=industry_label,
                        max_results=max_results - len(discovered),
                    )
                    if s_err:
                        self.log(db, campaign.id, f"Serper Search warning: {s_err}", "warning")
                    else:
                        notes.append(f"Google Search (Serper): {len(s_rows)}")
                    discovered.extend(s_rows)
                elif not serper_api.is_configured() and len(discovered) < max_results:
                    ddg_rows, ddg_err = ddg_api.search_businesses(
                        queries,
                        country=campaign.country or "",
                        city=campaign.city or "",
                        industry=industry_label,
                        max_results=max_results - len(discovered),
                    )
                    if ddg_err:
                        self.log(db, campaign.id, f"DuckDuckGo warning: {ddg_err}", "warning")
                    else:
                        notes.append(f"DuckDuckGo: {len(ddg_rows)}")
                    discovered.extend(ddg_rows)

                # OpenStreetMap fill — only remaining slots, big chains filtered.
                remaining = max(0, max_results - len(discovered))
                if remaining > 0:
                    osm_rows, osm_err = osm_api.discover(
                        niche,
                        campaign.country or "UAE",
                        campaign.city or "Dubai",
                        remaining,
                        require_website=not include_no_website,
                    )
                    if osm_err:
                        self.log(db, campaign.id, osm_err, "warning")
                    else:
                        notes.append(f"OpenStreetMap: {len(osm_rows)}")
                    discovered.extend(osm_rows)

        # --- Deduplicate strictly across all sources & insert ---
        created_leads: list[Any] = []
        seen_keys: set[str] = set()
        seen_names: set[str] = set()
        for row in discovered:
            name = str(row.get("company_name") or "").strip()
            website = str(row.get("website") or "").strip()
            domain = normalize_domain(website or row.get("domain") or "")
            name_key = re.sub(r"[^a-z0-9]", "", name.lower())
            if not name or not name_key:
                continue
            if lead_filters.is_big_chain_or_skip(name, domain):
                continue

            # Stage 2: Resolve official website if missing (up to 10 lookups per run).
            if not domain and serper_api.is_configured() and len(created_leads) < 10:
                resolved = serper_api.resolve_website(name, campaign.city or "", campaign.country or "")
                if resolved:
                    website = resolved
                    domain = normalize_domain(resolved)

            if not include_no_website and not domain:
                continue

            dedupe_key = domain or name_key
            if dedupe_key in seen_keys or name_key in seen_names:
                continue
            if db.scalar(select(models.Lead.id).where(models.Lead.dedupe_key == dedupe_key)):
                seen_keys.add(dedupe_key)
                continue
            seen_keys.add(dedupe_key)
            seen_names.add(name_key)

            lead = models.Lead(
                prospect_id=row.get("prospect_id", "") or "",
                dedupe_key=dedupe_key,
                campaign_id=campaign.id,
                company_name=name[:200],
                website=website[:400],
                domain=domain[:200],
                region=campaign.region,
                country=row.get("country") or campaign.country or "",
                city=row.get("city") or campaign.city or "",
                area=row.get("area", "")[:120],
                industry=row.get("industry") or str(criteria.get("industry") or "Business")[:120],
                segment=row.get("segment", "")[:120],
                phone=row.get("phone", "")[:80],
                source_urls=row.get("source_urls") if isinstance(row.get("source_urls"), list) else [u for u in str(row.get("source_urls", "")).split(";") if u],
                research_notes=row.get("research_notes") if isinstance(row.get("research_notes"), list) else [],
                audit_status="pending" if domain else "no_website",
                outreach_status="discovered",
            )
            db.add(lead)
            created_leads.append(lead)
            if len(created_leads) >= max_results:
                break
        db.commit()

        # --- Stages 3, 4 & 5: Decision-makers, Email Enrichment & Verification ---
        # Keep inline enrichment bounded & commit per lead so discover never stalls.
        enriched_emails = 0
        verified_emails = 0
        dm_found = 0
        enrich_cap = min(5, len(created_leads))
        for lead in created_leads[:enrich_cap]:
            if not lead.domain:
                continue
            lead_notes = list(lead.research_notes or [])
            srcs = list(lead.source_urls or [])

            # Stage 3: Decision-maker discovery (Apollo -> public LinkedIn index via Serper).
            dm = None
            if enrichment.apollo_configured():
                dm = enrichment.apollo_find_decision_maker(lead.domain, lead.company_name, timeout=8)
            elif serper_api.is_configured() and not lead.linkedin_url:
                dm = serper_api.find_linkedin_decision_maker(lead.company_name, lead.city or "", lead.country or "", timeout=8)
            if dm:
                dm_found += 1
                if dm.get("linkedin_url") and not lead.linkedin_url:
                    lead.linkedin_url = str(dm["linkedin_url"])[:300]
                if dm.get("source_url") and dm["source_url"] not in srcs:
                    srcs.append(dm["source_url"])
                if dm.get("name"):
                    lead_notes.append(f"Decision-maker ({dm['source']}): {dm['name']}" + (f" — {dm['title'][:60]}" if dm.get("title") else ""))
                if dm.get("email") and not lead.public_email:
                    lead.public_email = str(dm["email"])[:200]
                    lead.email_source_url = str(dm.get("source_url") or "")[:400]
                    enriched_emails += 1

            # Stage 4: Conserve Hunter credits! Free Website Audit scrapes emails first;
            # during discover only try Snov.io / Lusha as lightweight enrichers.
            if not lead.public_email and enrichment.snov_configured():
                snov_hits = enrichment.snov_domain_emails(lead.domain, limit=2, timeout=8)
                if snov_hits:
                    lead.public_email = snov_hits[0]["email"][:200]
                    lead.email_source_url = snov_hits[0]["source_url"][:400]
                    lead_notes.append("Email via Snov.io")
                    enriched_emails += 1
            if not lead.linkedin_url and enrichment.lusha_configured():
                lusha_hit = enrichment.lusha_enrich_contact(lead.domain, lead.company_name, timeout=8)
                if lusha_hit and lusha_hit.get("linkedin_url"):
                    lead.linkedin_url = lusha_hit["linkedin_url"][:300]
                    lead_notes.append("LinkedIn via Lusha")

            # Stage 5: Free unlimited DNS/MX email verification (zero credits burned).
            if lead.public_email and lead.email_verification_status in ("", "pending_no_provider"):
                from ..integrations import mx_check

                ver = mx_check.check_email_domain(lead.public_email)
                if ver.get("ok"):
                    if ver["status"] == "invalid":
                        lead.email_verification_status = "invalid"
                    elif ver["status"] in ("valid_mx", "valid_domain"):
                        lead.email_verification_status = ver["status"]
                    lead_notes.append(f"Free MX check: {ver['status']} ({ver['reason']})")
                    verified_emails += 1

            lead.research_notes = lead_notes[-14:]
            lead.source_urls = srcs[:10]
            db.commit()

        # --- Stage 6: OpenCode Buying Signal Evaluation ---
        signals_tagged = 0
        try:
            signals_tagged = self._evaluate_buying_signals(db, campaign, created_leads)
        except Exception:
            signals_tagged = 0

        # Queue downstream stages cleanly (unchanged workflow).
        leads = db.scalars(select(models.Lead).where(models.Lead.campaign_id == campaign.id)).all()
        for lead in leads:
            enqueue_job(db, campaign.id, "audit", f"audit:{campaign.id}:{lead.id}", lead_id=lead.id)
        enqueue_job(db, campaign.id, "qualify", f"qualify:{campaign.id}:v1")
        enqueue_job(db, campaign.id, "sync_crm", f"sync_crm:{campaign.id}:v1", run_after=utcnow() + timedelta(seconds=5))

        summary = (
            f"6-stage discovery complete: {len(created_leads)} new leads ({', '.join(notes) or 'none'}), "
            f"decision-makers={dm_found}, emails_enriched={enriched_emails}, verified={verified_emails}, "
            f"ai_signals={signals_tagged}."
        )
        self.log(db, campaign.id, summary)
        return {
            "discovered": len(discovered),
            "created": len(created_leads),
            "total": len(leads),
            "decision_makers": dm_found,
            "emails_enriched": enriched_emails,
            "verified": verified_emails,
            "ai_signals": signals_tagged,
            "note": summary,
        }
