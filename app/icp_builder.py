"""Dynamic ICP & target audience builder from any public business website URL.

Scrapes public homepage metadata and visible service/industry text (never invents
revenue, testimonials, or client counts). Returns a structured, editable ICP JSON
ready to store in `campaign.icp_criteria` so ONEBOX GTM works for any business.
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from lxml import html as lxml_html

USER_AGENT = "Mozilla/5.0 (compatible; BUILDICY-ONEBOX-GTM/1.0; +https://buildicy.com)"

# Deterministic keyword → suggested B2B/local niches & industry hints.
NICHE_RULES: tuple[tuple[tuple[str, ...], str, list[str]], ...] = (
    (("real estate", "property", "brokerage", "villa", "apartment", "realty"), "Real Estate",
     ["Real Estate Agencies", "Boutique Property Brokerages", "Property Management"]),
    (("bakery", "cake", "pastry", "homebake", "dessert", "sweet", "cafe", "coffee"), "Food & Bakery",
     ["Homebakes & Bakeries", "Cake Shops", "Specialty Cafes"]),
    (("restaurant", "dining", "kitchen", "catering", "food", "ramen", "noodle"), "Food & Beverage",
     ["Restaurants", "Cloud Kitchens", "Catering Businesses"]),
    (("dental", "clinic", "hospital", "doctor", "healthcare", "medical", "wellness"), "Healthcare",
     ["Dental Clinics", "Aesthetic Clinics", "Medical Practices"]),
    (("hotel", "resort", "stay", "hospitality", "airbnb", "booking"), "Hospitality",
     ["Boutique Hotels", "Short-Stay Operators", "Resorts"]),
    (("website", "web design", "seo", "social media", "reels", "marketing", "digital agency", "branding"), "Digital Growth Services",
     ["Real Estate Agencies", "Boutique Local Businesses", "Hospitality & Cafes"]),
    (("ecommerce", "shop", "apparel", "fashion", "store", "clothing", "jewel"), "E-commerce & Retail",
     ["D2C Fashion Brands", "Boutique Retail Stores", "Specialty E-commerce"]),
    (("saas", "software", "automation", "ai ", "cloud", "app development"), "Software & Technology",
     ["B2B SaaS Startups", "SME Service Firms", "Tech Agencies"]),
    (("fitness", "gym", "yoga", "salon", "spa", "beauty"), "Fitness & Beauty",
     ["Salons & Spas", "Boutique Gyms", "Wellness Studios"]),
)


def _normalize_url(raw: str) -> str:
    url = str(raw or "").strip()
    if not url:
        raise ValueError("Website URL is required")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or "." not in parsed.netloc:
        raise ValueError("Please enter a valid http/https website URL")
    return url


PRICE_RE = re.compile(r"(?:\$|USD\s*|€|£|₹|INR\s*|AED\s*)\s?\d[\d,]*(?:\.\d{1,2})?(?:\s*/\s*(?:mo|month|yr|year))?", re.IGNORECASE)
PLAN_NAMES = ("starter", "basic", "standard", "growth", "pro", "plus", "premium", "enterprise", "agency", "team", "free")


def _extract_packages_from_doc(doc: Any, source_url: str) -> list[dict[str, str]]:
    """Extract only visibly published plan names & prices from HTML (never invent prices)."""
    packages: list[dict[str, str]] = []
    seen: set[str] = set()
    # Look at short card/section text blocks that contain a currency price.
    for node in doc.xpath("//section | //article | //div[contains(@class,'price') or contains(@class,'plan') or contains(@class,'package') or contains(@class,'tier') or contains(@class,'card')]"):
        raw = re.sub(r"\s+", " ", " ".join(node.xpath(".//text()"))).strip()
        if not (10 <= len(raw) <= 420):
            continue
        prices = PRICE_RE.findall(raw)
        if not prices:
            continue
        low = raw.lower()
        name = next((p.title() for p in PLAN_NAMES if re.search(rf"\b{p}\b", low)), "")
        if not name:
            heading = re.sub(r"\s+", " ", " ".join(node.xpath(".//h1//text() | .//h2//text() | .//h3//text() | .//h4//text()"))).strip()
            name = heading[:40] if 2 <= len(heading) <= 40 else f"Plan ({prices[0].strip()})"
        price_str = " / ".join(dict.fromkeys(p.strip() for p in prices[:2]))
        key = f"{name.lower()}:{price_str.lower()}"
        if key in seen:
            continue
        seen.add(key)
        packages.append({"name": name, "price": price_str, "summary": raw[:140], "source_url": source_url})
        if len(packages) >= 6:
            break
    return packages


def _extract_site_signals(url: str, timeout: int = 12) -> dict[str, Any]:
    resp = requests.get(
        url,
        headers={"User-Agent": USER_AGENT},
        timeout=timeout,
        allow_redirects=True,
    )
    resp.raise_for_status()
    doc = lxml_html.fromstring(resp.content or b"<html></html>")
    title = " ".join(doc.xpath("//title/text()")).strip()
    meta_desc = " ".join(doc.xpath("//meta[translate(@name,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz')='description']/@content")).strip()
    headings = [
        re.sub(r"\s+", " ", h).strip()
        for h in doc.xpath("//h1//text() | //h2//text()")
        if h and h.strip()
    ]
    headings = [h for h in dict.fromkeys(headings) if 3 <= len(h) <= 120][:12]
    body_text = re.sub(r"\s+", " ", " ".join(doc.xpath("//body//*[not(self::script or self::style or self::noscript)]/text()"))).strip()
    snippet = body_text[:1800]
    emails = sorted(set(re.findall(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", body_text)))[:5]

    packages = _extract_packages_from_doc(doc, resp.url)
    # If no pricing found on homepage, check one linked /pricing or /plans page if present.
    if not packages:
        for href in doc.xpath("//a/@href"):
            low_h = str(href).lower()
            if any(k in low_h for k in ("pricing", "plans", "packages")):
                p_url = urljoin(resp.url, str(href))
                if urlparse(p_url).netloc == urlparse(resp.url).netloc:
                    try:
                        pr = requests.get(p_url, headers={"User-Agent": USER_AGENT}, timeout=min(8, timeout))
                        if pr.status_code == 200:
                            p_doc = lxml_html.fromstring(pr.content or b"<html></html>")
                            packages = _extract_packages_from_doc(p_doc, pr.url)
                    except Exception:
                        pass
                    break

    return {
        "url": resp.url,
        "domain": urlparse(resp.url).netloc.lower().removeprefix("www."),
        "title": title[:160],
        "meta_description": meta_desc[:300],
        "headings": headings,
        "text_snippet": snippet,
        "public_emails": [e for e in emails if "sentry" not in e.lower()][:3],
        "detected_packages": packages,
    }


def _infer_icp_deterministic(signals: dict[str, Any]) -> dict[str, Any]:
    hay = " ".join(
        [
            signals.get("title", ""),
            signals.get("meta_description", ""),
            " ".join(signals.get("headings") or []),
            signals.get("text_snippet", ""),
        ]
    ).lower()

    matched_industry = "Local & B2B Services"
    suggested_niches = ["Independent Local Businesses", "Service Providers", "Boutique Brands"]
    services_found: list[str] = []

    for keywords, industry, niches in NICHE_RULES:
        hits = [k.strip() for k in keywords if k in hay]
        if hits:
            if matched_industry == "Local & B2B Services":
                matched_industry = industry
                suggested_niches = list(niches)
            for h in hits:
                if h not in services_found:
                    services_found.append(h)

    qualification_signals = [
        "Active business with clear service offering",
        "Missing or outdated website / weak mobile experience",
        "No WhatsApp or clear lead-capture CTA on site",
        "Inactive or missing Instagram / LinkedIn / Facebook links",
        "Public business email, phone, or WhatsApp contact available",
    ]

    summary_parts = [p for p in [signals.get("title"), signals.get("meta_description")] if p]
    summary = " — ".join(summary_parts)[:260] or f"Business profile extracted from {signals.get('domain')}"

    return {
        "business_name": (signals.get("title") or signals.get("domain", "")).split("|")[0].split("—")[0].split("-")[0].strip()[:80],
        "business_url": signals.get("url", ""),
        "source_url": signals.get("url", ""),
        "domain": signals.get("domain", ""),
        "industry": matched_industry,
        "summary": summary,
        "detected_keywords": services_found[:10],
        "suggested_niches": suggested_niches,
        "target_audience": (
            f"Owners, founders, and managers of {', '.join(suggested_niches[:2]).lower()} "
            "who need stronger online presence, lead capture, or consistent digital growth."
        ),
        "qualification_signals": qualification_signals,
        "min_icp_score": 80,
        "target_leads": 50,
        "include_no_website": False,
        "headings_sample": (signals.get("headings") or [])[:6],
        "public_emails_detected": signals.get("public_emails") or [],
        "packages": signals.get("detected_packages") or [],
        "ai_assisted": False,
    }


def _parse_json_block(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    if not raw:
        return None
    # Strip markdown code fences if present.
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _enrich_icp_with_ai(db: Any, base: dict[str, Any], signals: dict[str, Any]) -> dict[str, Any]:
    from .model_router import generate_for_agent

    prompt = (
        "You are a B2B GTM strategist. Based ONLY on the scraped public website data below, "
        "return a strict JSON object with keys:\n"
        '  "business_name" (string),\n'
        '  "industry" (string),\n'
        '  "summary" (1 concise sentence, no invented stats/revenue/testimonials),\n'
        '  "suggested_niches" (array of 3-5 ideal buyer niches),\n'
        '  "target_audience" (1-2 sentences describing decision makers),\n'
        '  "buyer_personas" (array of 2-3 job titles/roles),\n'
        '  "pain_points" (array of 3 specific problems this business solves),\n'
        '  "search_queries" (array of 3-5 short queries to find POTENTIAL BUYERS/CUSTOMERS directly — e.g. "fashion boutique Chennai", "luxury hotel Dubai", "dental clinic Bengaluru" — NEVER search for competing agencies or the user\'s own service),\n'
        '  "objections" (array of 2 likely buyer objections),\n'
        '  "qualification_signals" (array of 4 observable signals of a good lead).\n\n'
        f"Domain: {signals.get('domain', '')}\n"
        f"Title: {signals.get('title', '')}\n"
        f"Meta: {signals.get('meta_description', '')}\n"
        f"Headings: {', '.join((signals.get('headings') or [])[:8])}\n"
        f"Body excerpt: {(signals.get('text_snippet') or '')[:900]}\n"
        "Output ONLY valid JSON."
    )

    routed = generate_for_agent(
        db,
        "market-researcher",
        prompt,
        system="Output ONLY valid JSON matching the requested keys. Never invent statistics, revenue, or testimonials.",
        validator=lambda txt: _parse_json_block(txt) is not None,
    )
    if not routed.get("text"):
        return base

    ai_data = _parse_json_block(routed["text"])
    if not ai_data:
        return base

    merged = dict(base)
    for str_key in ("business_name", "industry", "summary", "target_audience"):
        val = ai_data.get(str_key)
        if isinstance(val, str) and val.strip():
            merged[str_key] = val.strip()[:300]
    for list_key in ("suggested_niches", "buyer_personas", "pain_points", "search_queries", "objections", "qualification_signals"):
        val = ai_data.get(list_key)
        if isinstance(val, list):
            cleaned = [str(x).strip()[:160] for x in val if str(x).strip()]
            if cleaned:
                merged[list_key] = cleaned[:6]
    merged["ai_assisted"] = True
    merged["ai_model"] = routed.get("model", "")
    merged["ai_used_fallback"] = bool(routed.get("used_fallback"))
    return merged


def build_icp_from_url(raw_url: str, db: Any = None) -> dict[str, Any]:
    """Fetch a public website URL and return a structured, editable ICP payload.

    When `db` is provided and an AI provider (e.g. OpenCode Free Pool) is active,
    enriches the scraped baseline with AI-reasoned personas, pain points, niches,
    objections, and search queries — always falling back cleanly if AI fails.
    """
    url = _normalize_url(raw_url)
    signals = _extract_site_signals(url)
    base = _infer_icp_deterministic(signals)
    if db is not None:
        try:
            return _enrich_icp_with_ai(db, base, signals)
        except Exception:
            return base
    return base
