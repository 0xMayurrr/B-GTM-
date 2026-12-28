"""Free DuckDuckGo HTML web search discovery — no API key required.

Turns AI ICP `search_queries` (or campaign niche + city) into real candidate
business websites while filtering out directories, marketplaces, and social sites.
"""
from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import requests
from lxml import html as lxml_html

from common import normalize_domain

from .filters import is_big_chain_or_skip

DDG_URL = "https://html.duckduckgo.com/html/"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"

SKIP_DOMAINS = (
    "duckduckgo.com",
    "google.com",
    "bing.com",
    "yahoo.com",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "tiktok.com",
    "pinterest.com",
    "reddit.com",
    "wikipedia.org",
    "yelp.com",
    "tripadvisor.com",
    "zomato.com",
    "swiggy.com",
    "talabat.com",
    "justdial.com",
    "indiamart.com",
    "sulekha.com",
    "clutch.co",
    "goodfirms.co",
    "glassdoor.com",
    "indeed.com",
    "bayut.com",
    "propertyfinder.ae",
    "dubizzle.com",
    "amazon.com",
    "medium.com",
    "quora.com",
)


def _unwrap_ddg_url(href: str) -> str:
    raw = str(href or "").strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    parsed = urlparse(raw)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        qs = parse_qs(parsed.query)
        target = (qs.get("uddg") or [""])[0]
        if target:
            return unquote(target)
    return raw


def _should_skip(domain: str, title: str = "") -> bool:
    if not domain or "." not in domain:
        return True
    if any(domain == s or domain.endswith("." + s) for s in SKIP_DOMAINS):
        return True
    return is_big_chain_or_skip(title, domain)


def _clean_company_name(title: str, domain: str) -> str:
    txt = re.sub(r"\s+", " ", str(title or "")).strip()
    for sep in (" | ", " - ", " — ", " – ", " : "):
        if sep in txt:
            txt = txt.split(sep)[0].strip()
    if len(txt) < 2 or len(txt) > 80:
        return domain.split(".")[0].replace("-", " ").title()
    return txt


def search_businesses(
    queries: list[str],
    country: str = "",
    city: str = "",
    industry: str = "",
    max_results: int = 25,
    timeout: int = 15,
) -> tuple[list[dict[str, Any]], str]:
    """Run polite DuckDuckGo HTML searches and return deduplicated business candidates."""
    cleaned_queries = [str(q).strip() for q in (queries or []) if str(q).strip()][:5]
    if not cleaned_queries:
        return [], "no_search_queries"

    limit = max(1, min(100, int(max_results)))
    results: list[dict[str, Any]] = []
    seen_domains: set[str] = set()
    errors: list[str] = []

    for idx, query in enumerate(cleaned_queries):
        if len(results) >= limit:
            break
        if idx > 0:
            time.sleep(0.8)
        try:
            resp = requests.post(
                DDG_URL,
                data={"q": query, "kl": "wt-wt"},
                headers={"User-Agent": USER_AGENT},
                timeout=timeout,
            )
            if resp.status_code != 200:
                errors.append(f"HTTP {resp.status_code} for {query!r}")
                continue
            doc = lxml_html.fromstring(resp.text or "<html></html>")
        except Exception as exc:
            errors.append(f"{type(exc).__name__} for {query!r}")
            continue

        for anchor in doc.xpath("//a[contains(@class,'result__a')]"):
            href = _unwrap_ddg_url(anchor.get("href") or "")
            if not href.startswith(("http://", "https://")):
                continue
            domain = normalize_domain(href)
            title = "".join(anchor.xpath(".//text()")).strip()
            clean_name = _clean_company_name(title, domain)
            if _should_skip(domain, clean_name) or domain in seen_domains:
                continue
            seen_domains.add(domain)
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
                    "research_notes": [f"Discovered via free DuckDuckGo web search for '{query}'"],
                    "business_status": "OPERATIONAL",
                    "attribution": "DuckDuckGo Web Search",
                }
            )
            if len(results) >= limit:
                break

    err_msg = "; ".join(errors[:2]) if errors and not results else ""
    return results, err_msg
