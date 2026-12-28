"""Evidence-based Pain-Point Prospect Research Report builder.

Separates:
1. ICP Fit              (existing rubric score — unchanged)
2. Pain-Point Evidence  (verified weaknesses from public audit + source URLs)
3. Solution Fit         (matched confirmed BUILDICY / ONEBOX services)
4. Buying Intent        (real evidenced signals only — never invented)

Excludes/deprioritizes businesses that already have strong solutions (0-1 gaps).
"""
from __future__ import annotations

from typing import Any

# Maps real observed audit flags -> (category, problem, evidence_template, confirmed BUILDICY service)
FLAG_SPECS: dict[str, tuple[str, str, str, str]] = {
    "no_https": (
        "Website & Security",
        "Website is not served over HTTPS",
        "Public URL did not resolve to HTTPS ({url})",
        "Website development",
    ),
    "no_mobile_viewport": (
        "Website & UX",
        "Missing mobile viewport configuration",
        "No <meta name='viewport'> tag observed on {url}",
        "Website development",
    ),
    "old_copyright_year": (
        "Website & UX",
        "Website appears outdated",
        "Footer shows an older copyright year ({copyright_year}) on {url}",
        "Website development",
    ),
    "slow_response": (
        "Technology",
        "Slow homepage response time",
        "Homepage took {elapsed_ms} ms to load at {url}",
        "Website development",
    ),
    "missing_title": (
        "SEO & Visibility",
        "Missing HTML page title",
        "No <title> tag found on {url}",
        "SEO",
    ),
    "title_too_short": (
        "SEO & Visibility",
        "Page title is too short for search visibility",
        "Short <title> observed on {url}: '{title}'",
        "SEO",
    ),
    "title_too_long": (
        "SEO & Visibility",
        "Page title is overly long and likely truncated in search",
        "Long <title> observed on {url}: '{title}'",
        "SEO",
    ),
    "missing_meta_description": (
        "SEO & Visibility",
        "Missing Google meta description",
        "No <meta name='description'> tag found on {url}",
        "SEO",
    ),
    "meta_description_short": (
        "SEO & Visibility",
        "Meta description is too short to communicate value in search",
        "Short meta description observed on {url}",
        "SEO",
    ),
    "meta_description_long": (
        "SEO & Visibility",
        "Meta description exceeds recommended search snippet length",
        "Long meta description observed on {url}",
        "SEO",
    ),
    "missing_h1": (
        "SEO & Visibility",
        "Missing primary H1 heading",
        "No <h1> heading detected on {url}",
        "SEO",
    ),
    "multiple_h1": (
        "SEO & Visibility",
        "Multiple H1 headings dilute page structure",
        "More than one <h1> heading detected on {url}",
        "SEO",
    ),
    "high_missing_image_alt": (
        "SEO & Visibility",
        "Many images lack descriptive alt text",
        "High share of images missing alt attributes on {url}",
        "SEO",
    ),
    "no_structured_data": (
        "SEO & Visibility",
        "No structured data (Schema/JSON-LD) for rich search results",
        "0 JSON-LD blocks detected on {url}",
        "SEO",
    ),
    "no_social_links": (
        "Social Media",
        "No social media profiles linked on the website",
        "No Instagram/Facebook/LinkedIn/X links found on {url}",
        "Social media management",
    ),
    "no_blog_or_news": (
        "Social Media & Content",
        "No visible blog, updates, or content freshness section",
        "No blog/news/updates link observed on {url}",
        "Short-form video and reels",
    ),
    "no_whatsapp_link": (
        "Customer Journey",
        "No quick WhatsApp chat link for enquiries",
        "No wa.me or WhatsApp contact link detected on {url}",
        "Digital presence management",
    ),
    "no_visible_email_or_form": (
        "Customer Journey",
        "No clear email or enquiry form on the homepage",
        "No visible mailto: link or contact form observed on {url}",
        "Website development",
    ),
    "no_clear_cta": (
        "Customer Journey",
        "No prominent call-to-action observed on the homepage",
        "No clear enquiry/booking CTA text detected on {url}",
        "Website development",
    ),
    "no_testimonials_observed": (
        "Trust & Conversion",
        "No customer testimonials or reviews visible on the homepage",
        "No testimonials/reviews section observed on {url}",
        "Digital presence management",
    ),
    "no_tracking_detected": (
        "Marketing & Analytics",
        "No visible analytics or conversion tracking pixel detected",
        "No GA/GTM/Meta Pixel script detected on {url}",
        "Related digital growth services",
    ),
}


def _detect_buying_intent(notes: list[str]) -> tuple[str, list[str]]:
    """Return ONLY evidenced buying-intent signals already recorded in notes."""
    intent_markers = (
        "signal", "buying signal", "hiring", "launch", "new branch", "expansion", "rebrand",
    )
    evidenced = []
    for n in notes or []:
        s = str(n or "").strip()
        if not s:
            continue
        low = s.lower()
        if low.startswith(("opencode signal", "signal:")) or any(m in low for m in intent_markers):
            if not low.startswith(("icp ", "opportunity (", "discovered via", "google maps", "google search")):
                evidenced.append(s[:180])
    return ("Evidenced" if evidenced else "Unknown (no verified signal yet)", evidenced[:4])


def _product_context(campaign: Any) -> dict[str, Any]:
    """Derive product-specific naming & solution mapping from the campaign itself."""
    if campaign is None:
        return {"brand": "BUILDICY / ONEBOX", "is_custom": False, "industry": "", "pain_points": []}
    crit = campaign.icp_criteria if isinstance(campaign.icp_criteria, dict) else {}
    cname = str(getattr(campaign, "name", "") or "").strip()
    bname = str(crit.get("business_name") or "").strip()
    domain = str(crit.get("domain") or "").strip().lower()
    summary = str(crit.get("summary") or "").strip()
    is_onebox = ("onebox" in cname.lower() or "oru box" in cname.lower() or "onebox" in bname.lower() or "oru box" in bname.lower())
    is_custom = not is_onebox and (bool(cname) or (bool(domain) and "buildicy.com" not in domain))
    brand = (cname if is_custom and cname else (bname or domain or "BUILDICY / ONEBOX")).strip()
    return {
        "brand": brand,
        "is_custom": is_custom,
        "industry": str(crit.get("industry") or "").strip(),
        "summary": summary,
        "pain_points": [str(p).strip() for p in (crit.get("pain_points") or []) if str(p).strip()],
    }


def _map_service_for_product(default_service: str, category: str, ctx: dict[str, Any]) -> str:
    if not ctx.get("is_custom"):
        return default_service
    brand = ctx["brand"]
    ind = (ctx.get("industry") or "").lower()
    cat_low = (category or "").lower()
    pains = ctx.get("pain_points") or []
    # Match verified gap categories to the campaign's OWN product capability.
    if any(k in cat_low for k in ("customer journey", "trust", "marketing")):
        return pains[0][:65] if pains else f"{brand} — Lead capture & conversion automation"
    if any(k in ind for k in ("ai", "voice", "crm", "software", "automation", "tech")):
        if "social" in cat_low:
            return pains[1][:65] if len(pains) > 1 else f"{brand} — Automated enquiry follow-up"
        return pains[0][:65] if pains else f"{brand} — Custom digital & enquiry workflow"
    return pains[0][:65] if pains else f"{brand} — {default_service}"


def build_pain_point_report(lead: Any, icp_score: int = 0, campaign: Any = None) -> dict[str, Any]:
    """Generate a structured, evidence-only pain-point research report for one lead."""
    ctx = _product_context(campaign)
    audit_blob = lead.audit_findings or {}
    findings = audit_blob.get("findings") or {}
    raw = audit_blob.get("raw") or {}
    audit_status = str(lead.audit_status or findings.get("audit_status") or "").lower()
    source_url = str(findings.get("final_url") or raw.get("final_url") or lead.website or "").strip()
    flags = [str(f) for f in (findings.get("opportunity_flags") or [])]

    # Handle missing/unreachable websites honestly — never fabricate problems.
    if audit_status == "no_website" or (not lead.website and not source_url):
        intent_label, intent_items = _detect_buying_intent(list(lead.research_notes or []))
        return {
            "icp_fit": {"score": int(icp_score), "label": "High" if icp_score >= 80 else ("Moderate" if icp_score >= 60 else "Low")},
            "pain_point_evidence": {"score": 40, "gap_count": 1, "verified": True},
            "solution_fit": {"label": "Moderate", "services": ["Website development", "Digital presence management"]},
            "buying_intent": {"label": intent_label, "signals": intent_items},
            "opportunity_status": "moderate_opportunity",
            "excluded_reason": "",
            "problem_discovered": ["No active business website recorded"],
            "supporting_evidence": [
                {
                    "category": "Website & UX",
                    "problem": "No active business website recorded",
                    "evidence": f"Discovery sources listed no website for {lead.company_name}",
                    "source_url": (lead.source_urls or [""])[0],
                    "service": "Website development",
                }
            ],
            "recommended_services": ["Website development", "Digital presence management"],
            "why_approach": f"{lead.company_name} has no website listed in public discovery sources, which limits search visibility and direct enquiry capture.",
            "opening_angle": f"Noticed {lead.company_name} doesn't have a website linked publicly yet — happy to share a quick starter outline if getting enquiries online is on your radar.",
        }

    if audit_status != "ok":
        return {
            "icp_fit": {"score": int(icp_score), "label": "High" if icp_score >= 80 else ("Moderate" if icp_score >= 60 else "Low")},
            "pain_point_evidence": {"score": 0, "gap_count": 0, "verified": False},
            "solution_fit": {"label": "Unknown", "services": []},
            "buying_intent": {"label": "Unknown (site unreachable)", "signals": []},
            "opportunity_status": "pending_audit",
            "excluded_reason": f"Public audit status is '{audit_status or 'pending'}'; no verified evidence available yet.",
            "problem_discovered": [],
            "supporting_evidence": [],
            "recommended_services": [],
            "why_approach": "Wait for a successful public website audit before pitching.",
            "opening_angle": "",
        }

    fmt_ctx = {
        "url": source_url or lead.domain,
        "title": str(findings.get("title") or "")[:70],
        "copyright_year": str(findings.get("copyright_year") or "older year"),
        "elapsed_ms": str(raw.get("elapsed_ms") or "high"),
    }

    evidence_items: list[dict[str, str]] = []
    services_ordered: list[str] = []
    for flag in flags:
        spec = FLAG_SPECS.get(flag)
        if not spec:
            continue
        category, problem, ev_tpl, default_service = spec
        service = _map_service_for_product(default_service, category, ctx)
        evidence_items.append(
            {
                "flag": flag,
                "category": category,
                "problem": problem,
                "evidence": ev_tpl.format(**fmt_ctx),
                "source_url": source_url,
                "service": service,
            }
        )
        if service not in services_ordered:
            services_ordered.append(service)

    gap_count = len(evidence_items)
    pain_score = min(100, gap_count * 12)
    intent_label, intent_items = _detect_buying_intent(list(lead.research_notes or []))

    # Exclude businesses that already have strong solutions (0-1 minor gaps).
    if gap_count <= 1:
        return {
            "icp_fit": {"score": int(icp_score), "label": "High" if icp_score >= 80 else ("Moderate" if icp_score >= 60 else "Low")},
            "pain_point_evidence": {"score": pain_score, "gap_count": gap_count, "verified": True},
            "solution_fit": {"label": "Weak", "services": services_ordered},
            "buying_intent": {"label": intent_label, "signals": intent_items},
            "opportunity_status": "excluded_already_strong",
            "excluded_reason": "Already has strong public web/SEO/social fundamentals (0–1 minor gaps observed).",
            "problem_discovered": [e["problem"] for e in evidence_items],
            "supporting_evidence": evidence_items,
            "recommended_services": services_ordered,
            "why_approach": "Low priority / exclude — no meaningful digital gap observed on public site.",
            "opening_angle": "",
        }

    solution_fit_label = "Strong" if gap_count >= 4 else "Moderate"
    opp_status = "strong_opportunity" if gap_count >= 4 else "moderate_opportunity"
    top_problems = [e["problem"] for e in evidence_items[:4]]
    lead_problem = evidence_items[0]["problem"].lower()

    why_approach = (
        f"{lead.company_name} has {gap_count} verified public gap(s) "
        f"(e.g. {', '.join(p.lower() for p in top_problems[:3])}) that align with "
        f"{ctx['brand']}: {', '.join(services_ordered[:2])}."
    )
    opening_angle = (
        f"Looked at {source_url or lead.domain} and noticed {lead_problem} — "
        f"usually a straightforward win if you're looking to turn more visitors into enquiries in {lead.city or 'your market'}."
    )

    return {
        "product_name": ctx["brand"],
        "icp_fit": {"score": int(icp_score), "label": "High" if icp_score >= 80 else ("Moderate" if icp_score >= 60 else "Low")},
        "pain_point_evidence": {"score": pain_score, "gap_count": gap_count, "verified": True},
        "solution_fit": {"label": solution_fit_label, "services": services_ordered},
        "buying_intent": {"label": intent_label, "signals": intent_items},
        "opportunity_status": opp_status,
        "excluded_reason": "",
        "problem_discovered": [e["problem"] for e in evidence_items],
        "supporting_evidence": evidence_items[:8],
        "recommended_services": services_ordered,
        "why_approach": why_approach,
        "opening_angle": opening_angle,
    }
