#!/usr/bin/env python3
"""Lightweight public-website audit for BUILDICY / ONEBOX prospects.

Fetches a public homepage (and one public contact/about page when linked) and
records observed signals for mobile, SEO basics, conversion, social presence,
and branding. No logins, no paywall/CAPTCHA bypass, rate-limited.

Examples:
    python scripts/audit_site.py --input data/prospects/prospects.csv
    python scripts/audit_site.py --input data/prospects/prospects.csv --limit 5 --delay 1.5
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from typing import Any
from urllib.parse import urljoin, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import requests  # noqa: E402
from lxml import etree, html as lxml_html  # noqa: E402

from common import (  # noqa: E402
    AUDITS_DIR,
    ensure_dir,
    load_env,
    log_action,
    normalize_domain,
    now_iso,
    read_csv,
    slugify,
    today,
    write_csv,
    write_json,
)

USER_AGENT = "Mozilla/5.0 (compatible; BUILDICY-ONEBOX-Audit/1.0; +https://buildicy.com)"
SOCIAL_PATTERNS = {
    "instagram": r"(?:https?://)?(?:www\.)?instagram\.com/",
    "linkedin": r"(?:https?://)?(?:www\.)?linkedin\.com/",
    "facebook": r"(?:https?://)?(?:www\.)?facebook\.com/",
    "x": r"(?:https?://)?(?:www\.)?(?:x\.com|twitter\.com)/",
    "youtube": r"(?:https?://)?(?:www\.)?youtube\.com/",
    "tiktok": r"(?:https?://)?(?:www\.)?tiktok\.com/",
}
PORTAL_PATTERNS = ["bayut.com", "propertyfinder.ae", "dubizzle.com", "rightmove", "zoopla"]
CTA_WORDS = [
    "book", "schedule", "viewing", "viewings", "enquire", "enquiry", "inquire", "contact",
    "whatsapp", "call now", "get in touch", "request", "register", "find out", "talk to",
]
BLOG_WORDS = ["blog", "news", "insights", "articles", "journal", "media"]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
COPYRIGHT_RE = re.compile(r"(?:©|&copy;|copyright)\s*(?:(?:19|20)\d{2})", re.IGNORECASE)
YEAR_RE = re.compile(r"(20[1-2]\d)")


def fetch(url: str, timeout: int = 15) -> tuple[requests.Response | None, str, bool]:
    """Return (response, error, ssl_valid). Retries once without SSL verify to detect invalid certs."""
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"}
    try:
        resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True, verify=True)
        return resp, "", True
    except requests.exceptions.SSLError as exc:
        try:
            resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True, verify=False)
            return resp, f"ssl_error: {exc}", False
        except Exception as exc2:
            return None, f"ssl_error: {exc2}", False
    except requests.exceptions.RequestException as exc:
        return None, str(exc), True


def clean_text(value: str | None) -> str:
    return " ".join((value or "").split())


def visible_text(doc: Any) -> str:
    try:
        for bad in doc.xpath("//script|//style|//noscript"):
            bad.getparent().remove(bad)
        return clean_text(" ".join(doc.itertext()))
    except Exception:
        return ""


def extract_emails(text: str) -> list[str]:
    found = []
    for m in EMAIL_RE.findall(text or ""):
        e = m.lower().strip(".,;:()<>")
        if any(e.endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js")):
            continue
        if "example." in e or "sentry" in e or "wixpress" in e or "domain.com" in e:
            continue
        if e not in found:
            found.append(e)
    return found[:20]


def extract_page(doc: Any, base_url: str) -> dict[str, Any]:
    title = clean_text(doc.xpath("string(//title)")) if doc.xpath("//title") else ""
    metas = {}
    for m in doc.xpath("//meta"):
        name = (m.get("name") or m.get("property") or "").lower().strip()
        if name:
            metas[name] = m.get("content") or ""
    viewport = metas.get("viewport", "")
    description = metas.get("description", "")
    canonical = ""
    for link in doc.xpath("//link[@rel='canonical']"):
        canonical = link.get("href") or ""
    htmls = doc.xpath("/html")
    lang = htmls[0].get("lang", "") if htmls else ""
    h1s = [clean_text(h.text_content()) for h in doc.xpath("//h1")]
    h2s = [clean_text(h.text_content()) for h in doc.xpath("//h2")]
    images = doc.xpath("//img")
    images_missing_alt = sum(1 for img in images if not (img.get("alt") or "").strip())
    scripts = doc.xpath("//script")
    json_ld = [s for s in scripts if (s.get("type") or "").lower() == "application/ld+json"]
    links = []
    for a in doc.xpath("//a"):
        href = (a.get("href") or "").strip()
        text = clean_text(a.text_content())
        if href:
            links.append((href, text))
    hrefs = [urljoin(base_url, h) for h, _ in links]

    # Social links (exclude share/intent links)
    social: dict[str, list[str]] = {}
    for platform, pattern in SOCIAL_PATTERNS.items():
        found = []
        for href in hrefs:
            low = href.lower()
            if re.search(pattern, low) and not any(
                x in low for x in ("/share", "sharer", "sharearticle", "intent/tweet", "/share?" , "login", "signup")
            ):
                if href not in found:
                    found.append(href.split("?")[0].rstrip("/"))
        if found:
            social[platform] = found[:3]

    whatsapp = [h for h in hrefs if "wa.me/" in h.lower() or "api.whatsapp.com" in h.lower() or h.lower().startswith("whatsapp:")]
    tel_links = [h for h in hrefs if h.lower().startswith("tel:")]
    mailto_links = [h for h in hrefs if h.lower().startswith("mailto:")]
    text = visible_text(doc)
    emails = extract_emails(" ".join(mailto_links) + " " + text)
    phones = []
    for h in tel_links:
        p = re.sub(r"[^\d+]", "", h[4:])
        if p and p not in phones:
            phones.append(p)
    page_text_low = text.lower()
    has_form = bool(doc.xpath("//form"))
    has_blog = any(w in page_text_low for w in BLOG_WORDS) or any(
        any(w in (href or "").lower() or w in (txt or "").lower() for w in BLOG_WORDS) for href, txt in links
    )
    has_cta = any(w in page_text_low for w in CTA_WORDS)
    cta_texts = sorted({txt for _, txt in links if any(w in (txt or "").lower() for w in CTA_WORDS)})[:10]
    portal_links = sorted({h for h in hrefs if any(p in h.lower() for p in PORTAL_PATTERNS)})[:10]
    has_testimonials = any(w in page_text_low for w in ("testimonial", "what our clients", "client reviews", "google reviews", "trustpilot"))
    has_team = any(w in page_text_low for w in ("meet the team", "our team", "our agents", "our people", "leadership"))
    has_listings = any(w in page_text_low for w in ("for sale", "for rent", "properties", "listings", "off-plan", "off plan", "communities"))
    copyright_year = ""
    for m in COPYRIGHT_RE.finditer(doc.text_content() if doc is not None else ""):
        years = YEAR_RE.findall(m.group(0))
        if years:
            copyright_year = max(copyright_year, years[-1]) if copyright_year else years[-1]
    if not copyright_year:
        # Look for a copyright line containing a year in the visible text
        for line in re.findall(r"(?:©|copyright)[^\n]{0,80}", page_text_low):
            years = YEAR_RE.findall(line)
            if years:
                copyright_year = max(years)
    cms = ""
    html_low = etree.tostring(doc, encoding="unicode", method="html").lower() if doc is not None else ""
    for marker, name in (
        ("wp-content", "WordPress"),
        ("wixstatic", "Wix"),
        ("squarespace", "Squarespace"),
        ("webflow", "Webflow"),
        ("shopify", "Shopify"),
        ("__next_data__", "Next.js"),
        ("duda", "Duda"),
        ("godaddy", "GoDaddy Builder"),
    ):
        if marker in html_low:
            cms = name
            break
    tracking = []
    if "googletagmanager" in html_low or "gtag(" in html_low:
        tracking.append("Google Tag Manager/gtag")
    if "google-analytics" in html_low or "ga(" in html_low:
        tracking.append("Google Analytics")
    if "connect.facebook.net" in html_low or "fbq(" in html_low:
        tracking.append("Meta Pixel")
    if "hotjar" in html_low:
        tracking.append("Hotjar")
    if "clarity.ms" in html_low:
        tracking.append("Microsoft Clarity")

    return {
        "title": title,
        "meta_description": description,
        "meta_robots": metas.get("robots", ""),
        "viewport": viewport,
        "canonical": canonical,
        "lang": lang,
        "h1_count": len(h1s),
        "h1_texts": h1s[:5],
        "h2_count": len(h2s),
        "images_count": len(images),
        "images_missing_alt": images_missing_alt,
        "scripts_count": len(scripts),
        "json_ld_count": len(json_ld),
        "social": social,
        "whatsapp_links": whatsapp[:5],
        "tel_links": tel_links[:10],
        "mailto_links": mailto_links[:10],
        "emails_found": emails,
        "phones_found": phones[:10],
        "has_contact_form": has_form,
        "has_blog_or_news": has_blog,
        "has_cta": has_cta,
        "cta_texts": cta_texts,
        "has_testimonials": has_testimonials,
        "has_team_page_signal": has_team,
        "has_listings_signal": has_listings,
        "portal_links": portal_links,
        "copyright_year": copyright_year,
        "cms_guess": cms,
        "tracking": tracking,
        "links_count": len(links),
    }


def find_contact_url(doc: Any, base_url: str) -> str:
    candidates = []
    for a in doc.xpath("//a"):
        href = (a.get("href") or "").strip()
        text = clean_text(a.text_content()).lower()
        if not href or href.startswith("#") or href.startswith("mailto:") or href.startswith("tel:"):
            continue
        full = urljoin(base_url, href)
        if normalize_domain(full) != normalize_domain(base_url):
            continue
        low = full.lower()
        if any(w in low for w in ("/contact", "/about", "/enquire", "/get-in-touch", "/reach-us")) or any(
            w in text for w in ("contact", "about us", "get in touch")
        ):
            candidates.append(full)
    # Prefer contact pages
    for c in candidates:
        if "contact" in c.lower():
            return c
    return candidates[0] if candidates else ""


def build_opportunity_flags(page: dict[str, Any], meta: dict[str, Any]) -> list[str]:
    flags = []
    if not meta["https"]:
        flags.append("no_https")
    if meta["audit_status"] != "ok":
        flags.append("site_unreachable_or_error")
        return flags
    if not page["viewport"]:
        flags.append("no_mobile_viewport")
    title = page["title"]
    if not title:
        flags.append("missing_title")
    elif len(title) > 65:
        flags.append("title_too_long")
    elif len(title) < 15:
        flags.append("title_too_short")
    desc = page["meta_description"]
    if not desc:
        flags.append("missing_meta_description")
    elif len(desc) < 50:
        flags.append("meta_description_short")
    elif len(desc) > 170:
        flags.append("meta_description_long")
    if page["h1_count"] == 0:
        flags.append("missing_h1")
    elif page["h1_count"] > 1:
        flags.append("multiple_h1")
    if page["copyright_year"] and int(page["copyright_year"]) <= 2023:
        flags.append("old_copyright_year")
    if page["json_ld_count"] == 0:
        flags.append("no_structured_data")
    social_count = sum(len(v) for v in page["social"].values())
    if social_count == 0:
        flags.append("no_social_links")
    if not page["whatsapp_links"]:
        flags.append("no_whatsapp_link")
    if not page["emails_found"] and not page["has_contact_form"] and not page["mailto_links"]:
        flags.append("no_visible_email_or_form")
    if not page["has_cta"]:
        flags.append("no_clear_cta")
    if not page["has_blog_or_news"]:
        flags.append("no_blog_or_news")
    if not page["has_testimonials"]:
        flags.append("no_testimonials_observed")
    if meta["elapsed_ms"] > 3000:
        flags.append("slow_response")
    if page["images_count"] >= 5 and page["images_missing_alt"] / max(page["images_count"], 1) > 0.5:
        flags.append("high_missing_image_alt")
    if not page["tracking"]:
        flags.append("no_tracking_detected")
    if not page["has_listings_signal"]:
        flags.append("no_listings_signal")
    return flags


def audit_one(row: dict[str, Any]) -> dict[str, Any]:
    website = (row.get("website") or "").strip()
    domain = normalize_domain(website)
    audited_at = now_iso()
    result: dict[str, Any] = {
        "prospect_id": row.get("prospect_id", ""),
        "company_name": row.get("company_name", ""),
        "website": website,
        "domain": domain,
        "source_url": website,
        "audited_at": audited_at,
        "audit_status": "not_attempted",
        "http_status": "",
        "final_url": "",
        "https": False,
        "ssl_valid": None,
        "elapsed_ms": 0,
        "page_bytes": 0,
        "error": "",
        "contact_page_url": "",
        "contact_page_status": "",
        "contact_page_emails": [],
        "opportunity_flags": [],
        "opportunity_notes": [],
    }
    if not website:
        result["audit_status"] = "no_website"
        result["opportunity_flags"] = ["no_website"]
        result["opportunity_notes"] = ["No website in prospect record; verify before outreach."]
        return result
    url = website if "://" in website else "https://" + website
    t0 = time.time()
    resp, err, ssl_valid = fetch(url)
    elapsed = int((time.time() - t0) * 1000)
    result["elapsed_ms"] = elapsed
    result["ssl_valid"] = ssl_valid
    if resp is None:
        result["audit_status"] = "unreachable"
        result["error"] = err[:300]
        result["opportunity_flags"] = ["site_unreachable_or_error"]
        result["opportunity_notes"] = [f"Could not fetch site: {err[:160]}"]
        return result
    result["http_status"] = resp.status_code
    result["final_url"] = resp.url
    result["https"] = str(resp.url).lower().startswith("https://")
    result["page_bytes"] = len(resp.content or b"")
    if resp.status_code >= 400:
        result["audit_status"] = "http_error"
        result["error"] = f"HTTP {resp.status_code}"
        result["opportunity_flags"] = ["site_unreachable_or_error"]
        result["opportunity_notes"] = [f"Homepage returned HTTP {resp.status_code} at audit time."]
        return result
    ctype = (resp.headers.get("content-type") or "").lower()
    if "html" not in ctype and "xml" not in ctype:
        result["audit_status"] = "non_html"
        result["error"] = f"Content-Type {ctype}"
        return result
    try:
        doc = lxml_html.fromstring(resp.content)
    except Exception as exc:
        result["audit_status"] = "parse_error"
        result["error"] = str(exc)[:300]
        return result
    page = extract_page(doc, resp.url)
    result.update(page)
    result["audit_status"] = "ok"

    # Optional: fetch one public contact/about page for public contact details.
    contact_url = find_contact_url(doc, resp.url)
    if contact_url:
        result["contact_page_url"] = contact_url
        time.sleep(0.5)
        cresp, cerr, _ = fetch(contact_url)
        if cresp is not None:
            result["contact_page_status"] = cresp.status_code
            if cresp.status_code < 400 and "html" in (cresp.headers.get("content-type") or "").lower():
                try:
                    cdoc = lxml_html.fromstring(cresp.content)
                    cpage = extract_page(cdoc, cresp.url)
                    result["contact_page_emails"] = cpage["emails_found"]
                    all_emails = list(dict.fromkeys(list(result.get("emails_found", [])) + cpage["emails_found"]))
                    result["emails_found"] = all_emails[:20]
                    result["phones_found"] = list(dict.fromkeys(list(result.get("phones_found", [])) + cpage["phones_found"]))[:10]
                    for k, v in cpage["social"].items():
                        if k not in result["social"]:
                            result["social"][k] = v
                    if cpage["whatsapp_links"] and not result.get("whatsapp_links"):
                        result["whatsapp_links"] = cpage["whatsapp_links"]
                    if cpage["has_contact_form"]:
                        result["has_contact_form"] = True
                except Exception:
                    pass
        else:
            result["contact_page_status"] = f"error: {cerr[:120]}"

    result["opportunity_flags"] = build_opportunity_flags(result, result)
    # Human-readable evidence notes (only observed facts)
    notes = []
    if result["audit_status"] == "ok":
        notes.append(f"Homepage HTTP {result['http_status']} in {result['elapsed_ms']}ms; final URL {result['final_url']}")
        notes.append(f"Title: {result['title']!r} ({len(result['title'])} chars)")
        notes.append(f"Meta description: {'present' if result['meta_description'] else 'missing'} ({len(result['meta_description'])} chars)")
        notes.append(f"Mobile viewport meta: {'present' if result['viewport'] else 'missing'}")
        notes.append(f"H1 count: {result['h1_count']}; JSON-LD blocks: {result['json_ld_count']}; copyright year: {result['copyright_year'] or 'not observed'}")
        notes.append(f"Social links observed: {', '.join(result['social'].keys()) or 'none'}")
        notes.append(f"Public emails observed: {', '.join(result['emails_found']) or 'none'}; phones: {', '.join(result['phones_found']) or 'none'}")
        notes.append(f"Contact page checked: {result['contact_page_url'] or 'none'}")
    result["opportunity_notes"] = notes
    return result


def summary_row(a: dict[str, Any]) -> dict[str, Any]:
    social = a.get("social", {}) or {}
    return {
        "prospect_id": a.get("prospect_id", ""),
        "company_name": a.get("company_name", ""),
        "website": a.get("website", ""),
        "domain": a.get("domain", ""),
        "audit_status": a.get("audit_status", ""),
        "http_status": a.get("http_status", ""),
        "final_url": a.get("final_url", ""),
        "https": a.get("https", False),
        "ssl_valid": a.get("ssl_valid", ""),
        "elapsed_ms": a.get("elapsed_ms", ""),
        "title": a.get("title", ""),
        "title_length": len(a.get("title", "") or ""),
        "meta_description_length": len(a.get("meta_description", "") or ""),
        "viewport": bool(a.get("viewport")),
        "h1_count": a.get("h1_count", ""),
        "copyright_year": a.get("copyright_year", ""),
        "json_ld_count": a.get("json_ld_count", ""),
        "cms_guess": a.get("cms_guess", ""),
        "social_link_count": sum(len(v) for v in social.values()),
        "social_platforms": ";".join(social.keys()),
        "instagram_url": (social.get("instagram") or [""])[0],
        "linkedin_url": (social.get("linkedin") or [""])[0],
        "facebook_url": (social.get("facebook") or [""])[0],
        "x_url": (social.get("x") or [""])[0],
        "youtube_url": (social.get("youtube") or [""])[0],
        "tiktok_url": (social.get("tiktok") or [""])[0],
        "whatsapp_link": bool(a.get("whatsapp_links")),
        "emails_found": ";".join(a.get("emails_found", []) or []),
        "phones_found": ";".join(a.get("phones_found", []) or []),
        "contact_page_url": a.get("contact_page_url", ""),
        "has_contact_form": bool(a.get("has_contact_form")),
        "has_blog_or_news": bool(a.get("has_blog_or_news")),
        "has_cta": bool(a.get("has_cta")),
        "has_testimonials": bool(a.get("has_testimonials")),
        "has_tracking": bool(a.get("tracking")),
        "portal_links": ";".join(a.get("portal_links", []) or []),
        "images_count": a.get("images_count", ""),
        "images_missing_alt": a.get("images_missing_alt", ""),
        "opportunity_flags": ";".join(a.get("opportunity_flags", []) or []),
        "audited_at": a.get("audited_at", ""),
    }


def main() -> int:
    load_env()
    parser = argparse.ArgumentParser(description="Audit prospect websites (public pages)")
    parser.add_argument("--input", default="data/prospects/prospects.csv")
    parser.add_argument("--output-dir", default=str(AUDITS_DIR))
    parser.add_argument("--summary", default=str(AUDITS_DIR / "audit-summary.csv"))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--only-ids", default="", help="Comma-separated prospect IDs")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds between sites")
    parser.add_argument("--timeout", type=int, default=15)
    parser.add_argument("--skip-existing", action="store_true")
    args = parser.parse_args()

    rows = read_csv(args.input)
    if not rows:
        print(f"No rows found in {args.input}")
        return 1
    only = {x.strip() for x in args.only_ids.split(",") if x.strip()}
    if only:
        rows = [r for r in rows if r.get("prospect_id") in only]
    if args.limit:
        rows = rows[: args.limit]

    out_dir = ensure_dir(type(AUDITS_DIR)(args.output_dir))
    summary: list[dict[str, Any]] = []
    done = 0
    for i, row in enumerate(rows, 1):
        website = (row.get("website") or "").strip()
        domain = normalize_domain(website)
        key = slugify(domain or row.get("prospect_id") or f"row-{i}")
        audit_path = out_dir / f"{key}.json"
        if args.skip_existing and audit_path.exists():
            existing = __import__("json").loads(audit_path.read_text(encoding="utf-8"))
            summary.append(summary_row(existing))
            continue
        if not website:
            audit = audit_one(row)
        else:
            audit = audit_one(row)
        write_json(audit_path, audit)
        summary.append(summary_row(audit))
        done += 1
        print(f"[{i}/{len(rows)}] {row.get('prospect_id','')} {row.get('company_name','')[:40]:40s} -> {audit['audit_status']} flags={len(audit.get('opportunity_flags', []))}")
        if args.delay and i < len(rows):
            time.sleep(args.delay)

    # Merge with existing summary rows for domains not in this run
    summary_path = type(AUDITS_DIR)(args.summary)
    existing_rows = read_csv(summary_path) if summary_path.exists() else []
    by_key = {r.get("prospect_id") or normalize_domain(r.get("website", "")): r for r in existing_rows}
    for r in summary:
        by_key[r.get("prospect_id") or normalize_domain(r.get("website", ""))] = r
    merged = list(by_key.values())
    fieldnames = list(summary[0].keys()) if summary else (list(existing_rows[0].keys()) if existing_rows else [])
    if merged and fieldnames:
        write_csv(summary_path, merged, fieldnames=fieldnames)
    log_action("audit_site.run", f"audited={done} total_summary={len(merged)}")
    print(f"Audited {done} sites; summary: {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
