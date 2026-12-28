"""Free-tier Serper.dev (Google Search + Google Maps Places JSON API) discovery.

Endpoints:
- POST https://google.serper.dev/places (real Google Maps businesses, phones, ratings, websites)
- POST https://google.serper.dev/search (real Google Search, buying signals, website resolution, public LinkedIn index)

Requires: SERPER_API_KEY (free signup at https://serper.dev — 2,500 free queries, no card).
Never logs or exposes `SERPER_API_KEY`.
"""
from __future__ import annotations

import os
import re
from typing import Any

import requests

from common import normalize_domain

from .filters import is_big_chain_or_skip

SERPER_SEARCH_URL = "https://google.serper.dev/search"
SERPER_PLACES_URL = "https://google.serper.dev/places"

LISTICLE_PATTERNS = (
    "top 10", "top 5", "top 15", "top 20", "best ", "guide to", "how to ",
    "vs ", "list of", "directory", "reviews of", "near me", "wikipedia",
    "reddit", "quora", "agencies in", "agency for", "companies in ",
)


def is_configured() -> bool:
    return bool(os.getenv("SERPER_API_KEY", "").strip())


def _gl(country: str) -> str:
    low = (country or "").lower()
    if "india" in low:
        return "in"
    if "uae" in low or "emirates" in low:
        return "ae"
    if "kingdom" in low or low == "uk":
        return "gb"
    if "australia" in low:
        return "au"
    if "canada" in low:
        return "ca"
    if "singapore" in low:
        return "sg"
    return "us"


def check_auth(timeout: int = 12) -> tuple[bool, str]:
    key = os.getenv("SERPER_API_KEY", "").strip()
    if not key:
        return False, "SERPER_API_KEY missing (free key at https://serper.dev)"
    try:
        resp = requests.post(
            SERPER_SEARCH_URL,
            headers={"X-API-KEY": key, "Content-Type": "application/json"},
            json={"q": "coffee shop", "num": 1},
            timeout=timeout,
        )
        if resp.status_code == 200:
            return True, "Serper Google Search + Maps connected"
        return False, f"Serper HTTP {resp.status_code}"
    except Exception as exc:
        return False, f"Serper error: {type(exc).__name__}"


def _clean_company_name(title: str, domain: str) -> str:
    txt = re.sub(r"\s+", " ", str(title or "")).strip()
    for sep in (" | ", " - ", " — ", " – ", " : "):
        if sep in txt:
            txt = txt.split(sep)[0].strip()
    if len(txt) < 2 or len(txt) > 80:
        return domain.split(".")[0].replace("-", " ").title()
    return txt


def _is_article_title(title: str) -> bool:
    low = str(title or "").lower()
    return any(p in low for p in LISTICLE_PATTERNS)


def _with_city(query: str, city: str) -> str:
    q = str(query or "").strip()
    c = str(city or "").strip()
    if c and c.lower() not in q.lower():
        return f"{q} {c}"
    return q


def search_places(
    queries: list[str],
    country: str = "",
    city: str = "",
    industry: str = "",
    max_results: int = 30,
    timeout: int = 15,
) -> tuple[list[dict[str, Any]], str]:
    """Discover real Google Maps businesses (with phones, ratings, addresses & websites)."""
    key = os.getenv("SERPER_API_KEY", "").strip()
    if not key:
        return [], "SERPER_API_KEY missing"

    cleaned_queries = [_with_city(q, city) for q in (queries or []) if str(q).strip()][:5]
    if not cleaned_queries:
        return [], "no_search_queries"

    limit = max(1, min(100, int(max_results)))
    results: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    errors: list[str] = []
    gl = _gl(country)

    for query in cleaned_queries:
        if len(results) >= limit:
            break
        try:
            resp = requests.post(
                SERPER_PLACES_URL,
                headers={"X-API-KEY": key, "Content-Type": "application/json"},
                json={"q": query, "gl": gl, "hl": "en"},
                timeout=timeout,
            )
            if resp.status_code != 200:
                errors.append(f"HTTP {resp.status_code} for {query!r}")
                continue
            places = (resp.json() or {}).get("places") or []
        except Exception as exc:
            errors.append(f"{type(exc).__name__} for {query!r}")
            continue

        for p in places:
            name = str(p.get("title") or "").strip()
            website = str(p.get("website") or "").strip()
            if not name or not website:
                continue
            if not website.startswith(("http://", "https://")):
                website = "https://" + website
            domain = normalize_domain(website)
            if not domain or "." not in domain or domain in seen_keys:
                continue
            if is_big_chain_or_skip(name, domain):
                continue
            seen_keys.add(domain)
            address = str(p.get("address") or "").strip()
            phone = str(p.get("phoneNumber") or "").strip()
            rating = p.get("rating")
            reviews = p.get("ratingCount")
            note = f"Google Maps via Serper for '{query}'"
            if rating:
                note += f" (rating {rating}, {reviews or 0} reviews)"
            results.append(
                {
                    "company_name": name[:160],
                    "website": f"https://{domain}",
                    "domain": domain,
                    "country": country,
                    "city": city,
                    "area": address[:120],
                    "industry": industry or str(p.get("category") or "Business"),
                    "segment": str(p.get("category") or query)[:80],
                    "phone": phone[:80],
                    "rating": str(rating or ""),
                    "review_count": str(reviews or ""),
                    "source_urls": [website],
                    "research_notes": [note],
                    "business_status": "OPERATIONAL",
                    "attribution": "Serper Google Maps",
                }
            )
            if len(results) >= limit:
                break

    err_msg = "; ".join(errors[:2]) if errors and not results else ""
    return results, err_msg


def search_businesses(
    queries: list[str],
    country: str = "",
    city: str = "",
    industry: str = "",
    max_results: int = 25,
    timeout: int = 15,
) -> tuple[list[dict[str, Any]], str]:
    """Run Serper Google Search queries and return clean, non-listicle SMB candidates."""
    key = os.getenv("SERPER_API_KEY", "").strip()
    if not key:
        return [], "SERPER_API_KEY missing"

    cleaned_queries = [_with_city(q, city) for q in (queries or []) if str(q).strip()][:5]
    if not cleaned_queries:
        return [], "no_search_queries"

    limit = max(1, min(100, int(max_results)))
    results: list[dict[str, Any]] = []
    seen_domains: set[str] = set()
    errors: list[str] = []
    gl = _gl(country)

    for query in cleaned_queries:
        if len(results) >= limit:
            break
        try:
            resp = requests.post(
                SERPER_SEARCH_URL,
                headers={"X-API-KEY": key, "Content-Type": "application/json"},
                json={"q": query, "gl": gl, "hl": "en", "num": 20},
                timeout=timeout,
            )
            if resp.status_code != 200:
                errors.append(f"HTTP {resp.status_code} for {query!r}")
                continue
            organic = (resp.json() or {}).get("organic") or []
        except Exception as exc:
            errors.append(f"{type(exc).__name__} for {query!r}")
            continue

        for item in organic:
            href = str(item.get("link") or "").strip()
            raw_title = str(item.get("title") or "").strip()
            if not href.startswith(("http://", "https://")) or _is_article_title(raw_title):
                continue
            domain = normalize_domain(href)
            if not domain or "." not in domain or domain in seen_domains:
                continue
            clean_name = _clean_company_name(raw_title, domain)
            if is_big_chain_or_skip(clean_name, domain):
                continue
            seen_domains.add(domain)
            snippet = str(item.get("snippet") or "").strip()
            results.append(
                {
                    "company_name": clean_name,
                    "website": f"https://{domain}",
                    "domain": domain,
                    "country": country,
                    "city": city,
                    "area": "",
                    "industry": industry or "Business",
                    "segment": query[:80],
                    "phone": "",
                    "source_urls": [href],
                    "research_notes": [f"Google Search via Serper for '{query}'" + (f" — {snippet[:140]}" if snippet else "")],
                    "business_status": "OPERATIONAL",
                    "attribution": "Serper Google Search",
                }
            )
            if len(results) >= limit:
                break

    err_msg = "; ".join(errors[:2]) if errors and not results else ""
    return results, err_msg


def resolve_website(company_name: str, city: str = "", country: str = "", timeout: int = 10) -> str:
    """Stage 2: Resolve a company's official website via Serper Google Search."""
    key = os.getenv("SERPER_API_KEY", "").strip()
    if not key or not company_name:
        return ""
    try:
        resp = requests.post(
            SERPER_SEARCH_URL,
            headers={"X-API-KEY": key, "Content-Type": "application/json"},
            json={"q": f'"{company_name}" {city} official website'.strip(), "gl": _gl(country), "num": 5},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return ""
        for item in (resp.json() or {}).get("organic") or []:
            href = str(item.get("link") or "").strip()
            if not href.startswith(("http://", "https://")):
                continue
            dom = normalize_domain(href)
            if dom and not is_big_chain_or_skip(company_name, dom):
                return f"https://{dom}"
    except Exception:
        pass
    return ""


def find_linkedin_decision_maker(company_name: str, city: str = "", country: str = "", timeout: int = 10) -> dict[str, str] | None:
    """Stage 3: ToS-safe public Google index lookup for decision-maker LinkedIn URL (no LinkedIn scraping)."""
    key = os.getenv("SERPER_API_KEY", "").strip()
    if not key or not company_name:
        return None
    try:
        resp = requests.post(
            SERPER_SEARCH_URL,
            headers={"X-API-KEY": key, "Content-Type": "application/json"},
            json={"q": f'site:linkedin.com/in "{company_name}" (founder OR owner OR CEO OR director) {city}'.strip(), "gl": _gl(country), "num": 3},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None
        for item in (resp.json() or {}).get("organic") or []:
            href = str(item.get("link") or "").strip()
            if "linkedin.com/in/" in href.lower():
                title = str(item.get("title") or "").split("|")[0].split("-")[0].strip()
                snippet = str(item.get("snippet") or "").strip()
                return {
                    "source": "google_linkedin_index",
                    "name": title[:100],
                    "title": snippet[:120],
                    "linkedin_url": href[:300],
                    "source_url": href[:300],
                }
    except Exception:
        pass
    return None
