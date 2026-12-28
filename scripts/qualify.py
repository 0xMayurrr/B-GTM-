#!/usr/bin/env python3
"""Compute ICP scores (0-100) from prospect + audit data.

Rubric (config/icp.json):
  Industry fit 25 | Website opportunity 20 | Social opportunity 20 |
  Business activity 15 | Verified contact 10 | Buying signals 10

Scoring is evidence-based and conservative. Outreach still requires email
verification, suppression/eligibility checks, and a human-approved campaign.

Examples:
    python scripts/qualify.py
    python scripts/qualify.py --audits data/audits/audit-summary.csv
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (  # noqa: E402
    AUDITS_DIR,
    PROSPECTS_DIR,
    REPORTS_DIR,
    ensure_dir,
    load_config,
    log_action,
    normalize_domain,
    read_csv,
    today,
    write_csv,
)

SEGMENT_KEYWORDS = [
    "real estate", "realty", "properties", "property", "estates", "estate",
    "homes", "brokers", "brokerage", "realtors", "realty", "luxury",
    "holiday homes", "property management",
]
TARGET_SEGMENTS = {
    "real estate agency", "boutique property brokerage", "independent real estate firm",
    "luxury property agency", "property management company", "real estate",
}


def to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes", "y")


def to_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(str(value).strip()))
    except Exception:
        return default


def audit_map(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    out = {}
    for row in rows:
        pid = row.get("prospect_id", "")
        dom = normalize_domain(row.get("website") or row.get("domain"))
        if pid:
            out[pid] = row
        if dom:
            out["domain:" + dom] = row
    return out


def is_target_segment(segment: str, company_name: str) -> bool:
    s = (segment or "").strip().lower()
    if s in TARGET_SEGMENTS:
        return True
    if any(k in s for k in ("real estate", "property", "brokerage", "luxury", "agency")):
        return True
    name = (company_name or "").lower()
    return any(k in name for k in SEGMENT_KEYWORDS)


def score_prospect(
    p: dict[str, str],
    a: dict[str, str] | None,
    signals: list[dict[str, str]],
) -> dict[str, Any]:
    pid = p.get("prospect_id", "")
    company = p.get("company_name", "")
    segment = p.get("segment", "")
    city = (p.get("city") or "") + " " + (p.get("area") or "")
    industry = p.get("industry", "")
    website = p.get("website", "")
    audit_status = (a or {}).get("audit_status", "")
    flags = set(((a or {}).get("opportunity_flags") or "").split(";")) if a else set()
    evidence: dict[str, list[str]] = {}

    # --- 1. Industry fit (25) ---
    fit = 0
    if is_target_segment(segment, company):
        fit += 20
        evidence["industry_fit"] = [f"Target segment: {segment or 'inferred from company name'}"]
    elif "real estate" in (industry or "").lower():
        fit += 10
        evidence["industry_fit"] = ["Real-estate industry but segment not explicitly target"]
    if "dubai" in (city + " " + str(p.get("source_urls", "")) + " " + website).lower():
        fit += 5
        evidence.setdefault("industry_fit", []).append("Dubai location evidence present")
    fit = min(fit, 25)

    # --- 2. Website improvement opportunity (20) ---
    web_score = 0
    web_reasons: list[str] = []
    if not a:
        web_reasons.append("No audit available")
    elif audit_status == "no_website":
        web_score = 5
        web_reasons.append("No website found in record")
    elif audit_status in ("unreachable", "http_error"):
        web_score = 5
        web_reasons.append(f"Site not reachable at audit time ({audit_status})")
    elif audit_status == "ok":
        weight = {
            "no_https": 3,
            "no_mobile_viewport": 4,
            "missing_title": 2,
            "title_too_long": 1,
            "title_too_short": 1,
            "missing_meta_description": 2,
            "meta_description_short": 1,
            "meta_description_long": 1,
            "missing_h1": 1,
            "multiple_h1": 1,
            "old_copyright_year": 3,
            "no_structured_data": 1,
            "no_whatsapp_link": 2,
            "no_clear_cta": 2,
            "high_missing_image_alt": 1,
            "slow_response": 2,
            "no_blog_or_news": 1,
            "no_tracking_detected": 1,
        }
        for flag, pts in weight.items():
            if flag in flags:
                web_score += pts
                web_reasons.append(flag)
        if "no_visible_email_or_form" in flags:
            web_score += 2
            web_reasons.append("no_visible_email_or_form")
        web_score = min(web_score, 20)
    else:
        web_reasons.append(f"Audit status: {audit_status}")

    # --- 3. Social media opportunity (20) ---
    social_score = 0
    social_reasons: list[str] = []
    if a and audit_status == "ok":
        count = to_int(a.get("social_link_count"))
        if count == 0:
            social_score += 8
            social_reasons.append("no social links observed on site")
        elif count == 1:
            social_score += 4
            social_reasons.append("only one social platform linked")
        elif count == 2:
            social_score += 2
            social_reasons.append("two social platforms linked")
        else:
            social_score += 1
            social_reasons.append("three+ social platforms linked")
        platforms = (a.get("social_platforms") or "").lower()
        if "instagram" not in platforms:
            social_score += 4
            social_reasons.append("no Instagram link observed")
        if "youtube" not in platforms and "tiktok" not in platforms:
            social_score += 4
            social_reasons.append("no YouTube/TikTok (short-form video) link observed")
        if not to_bool(a.get("has_testimonials")):
            social_score += 4
            social_reasons.append("no testimonials/reviews observed on homepage")
        social_score = min(social_score, 20)
    else:
        social_reasons.append("No live-site audit for social observations")

    # --- 4. Business activity (15) ---
    activity = 0
    activity_reasons: list[str] = []
    if a and audit_status == "ok":
        activity += 5
        activity_reasons.append("live website verified")
        if to_bool(a.get("whatsapp_link")) or (a.get("phones_found") or "").strip():
            activity += 3
            activity_reasons.append("public phone/WhatsApp observed")
        if (a.get("emails_found") or "").strip() or to_bool(a.get("has_contact_form")):
            activity += 3
            activity_reasons.append("public email or contact form observed")
        if to_int(p.get("review_count")) > 0 or (p.get("rating") or "").strip():
            activity += 2
            activity_reasons.append("Google Maps rating/reviews present")
        elif to_bool(a.get("has_team_page_signal")) or to_bool(a.get("has_listings_signal")):
            activity += 2
            activity_reasons.append("team/listings signal on homepage")
        year = to_int(a.get("copyright_year"))
        if (year and year >= 2024) or to_bool(a.get("has_blog_or_news")) or to_bool(a.get("has_listings_signal")):
            activity += 2
            activity_reasons.append("recent content signal (copyright/blog/listings)")
        activity = min(activity, 15)
    else:
        activity_reasons.append("No live-site verification")

    # --- 5. Verified contact availability (10) ---
    contact = 0
    contact_reasons: list[str] = []
    audit_email = (a or {}).get("emails_found", "") or ""
    prospect_email = (p.get("public_email") or "").strip()
    prospect_email_src = (p.get("email_source_url") or "").strip()
    public_email = ""
    email_source = ""
    if prospect_email and prospect_email_src:
        public_email = prospect_email
        email_source = prospect_email_src
    elif audit_email:
        public_email = audit_email.split(";")[0].strip()
        email_source = (a or {}).get("contact_page_url") or (a or {}).get("final_url") or website
    if public_email:
        contact += 6
        contact_reasons.append(f"public email {public_email} found at {email_source}")
    phone_present = bool((p.get("phone") or p.get("whatsapp") or "").strip()) or bool((a or {}).get("phones_found", "").strip())
    if phone_present:
        contact += 3
        contact_reasons.append("public phone observed")
    if to_bool((a or {}).get("whatsapp_link")) or bool((p.get("whatsapp") or "").strip()):
        contact += 2
        contact_reasons.append("WhatsApp contact observed")
    if not public_email and to_bool((a or {}).get("has_contact_form")):
        contact += 4
        contact_reasons.append("contact form only (no public email)")
    contact = min(contact, 10)

    # --- 6. Buying signals (10) ---
    sig_score = 0
    sig_reasons: list[str] = []
    weights = {
        "hiring_marketing": 6, "marketing_hire": 6, "new_office_or_expansion": 6,
        "office_expansion": 6, "new_project_launch": 5, "project_launch": 5,
        "recent_rebrand": 4, "rebrand": 4, "active_paid_ads": 4, "paid_ads": 4,
        "outdated_site": 3, "leadership_change": 3, "news_mention": 3, "other": 2,
    }
    for s in signals:
        if (s.get("prospect_id") or "") != pid and (normalize_domain(s.get("website")) != normalize_domain(website)):
            continue
        if not (s.get("source_url") or "").strip() or not (s.get("evidence") or "").strip():
            continue
        w = weights.get((s.get("signal_type") or "").strip().lower(), 2)
        sig_score += w
        sig_reasons.append(f"{s.get('signal_type')}: {s.get('evidence')[:120]} ({s.get('source_url')})")
    sig_score = min(sig_score, 10)

    total = fit + web_score + social_score + activity + contact + sig_score
    source_evidence = bool((p.get("source_urls") or "").strip() or website.strip())
    has_verified_contact = bool(public_email and email_source)
    suppressed = False  # local suppression check is done by crm/sending controller; empty initially
    if total >= 80 and has_verified_contact and source_evidence and audit_status == "ok":
        qualification_status = "icp_qualified_pending_verification"
    elif total >= 60:
        qualification_status = "needs_verification"
    else:
        qualification_status = "rejected_low_score"

    score_evidence = {
        "industry_fit": {"score": fit, "max": 25, "reasons": evidence.get("industry_fit", [])},
        "website_improvement_opportunity": {"score": web_score, "max": 20, "reasons": web_reasons},
        "social_media_opportunity": {"score": social_score, "max": 20, "reasons": social_reasons},
        "business_activity": {"score": activity, "max": 15, "reasons": activity_reasons},
        "verified_contact_availability": {"score": contact, "max": 10, "reasons": contact_reasons},
        "buying_signals": {"score": sig_score, "max": 10, "reasons": sig_reasons},
    }
    return {
        "prospect_id": pid,
        "company_name": company,
        "website": website,
        "segment": segment,
        "city": p.get("city", ""),
        "area": p.get("area", ""),
        "icp_score": total,
        "industry_fit_score": fit,
        "website_opportunity_score": web_score,
        "social_opportunity_score": social_score,
        "business_activity_score": activity,
        "contact_availability_score": contact,
        "buying_signals_score": sig_score,
        "score_evidence": json.dumps(score_evidence, ensure_ascii=False),
        "confidence": "high" if (has_verified_contact and (a or {}).get("audit_status") == "ok") else ("medium" if audit_status == "ok" else "low"),
        "qualification_status": qualification_status,
        "has_verified_contact": has_verified_contact,
        "public_email": public_email,
        "email_source_url": email_source,
        "email_verification_status": "pending_no_provider" if public_email else "no_public_email",
        "suppression_check_status": "local_clear" if not suppressed else "suppressed",
        "contact_eligibility_status": "pending_human_review",
        "suppression_checked": not suppressed,
        "audit_status": audit_status,
        "opportunity_flags": ";".join(sorted(flags)),
        "top_opportunity_1": (sorted(flags)[0] if flags else ""),
        "top_opportunity_2": (sorted(flags)[1] if len(flags) > 1 else ""),
        "top_opportunity_3": (sorted(flags)[2] if len(flags) > 2 else ""),
        "qualified_at": today(),
        "notes": p.get("notes", ""),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Compute ICP scores")
    parser.add_argument("--prospects", default=str(PROSPECTS_DIR / "prospects.csv"))
    parser.add_argument("--audits", default=str(AUDITS_DIR / "audit-summary.csv"))
    parser.add_argument("--signals", default=str(PROSPECTS_DIR / "signals.csv"))
    parser.add_argument("--out-qualified", default=str(PROSPECTS_DIR / "qualified.csv"))
    parser.add_argument("--out-rejected", default=str(PROSPECTS_DIR / "rejected.csv"))
    parser.add_argument("--report", default=str(REPORTS_DIR / "qualification-report.md"))
    args = parser.parse_args()

    prospects = read_csv(args.prospects)
    if not prospects:
        print(f"No prospects found in {args.prospects}")
        return 1
    audits = audit_map(read_csv(args.audits))
    signals = read_csv(args.signals)

    results = []
    for p in prospects:
        pid = p.get("prospect_id", "")
        a = audits.get(pid) or audits.get("domain:" + normalize_domain(p.get("website")))
        results.append(score_prospect(p, a, signals))

    results.sort(key=lambda r: int(r["icp_score"]), reverse=True)
    qualified = [r for r in results if r["icp_score"] >= 80]
    needs = [r for r in results if 60 <= r["icp_score"] < 80]
    rejected = [r for r in results if r["icp_score"] < 60]

    ensure_dir(PROSPECTS_DIR)
    fieldnames = list(results[0].keys())
    write_csv(args.out_qualified, results, fieldnames=fieldnames)
    write_csv(args.out_rejected, rejected, fieldnames=fieldnames)

    dist = Counter()
    for r in results:
        s = int(r["icp_score"])
        if s >= 80:
            dist["80-100"] += 1
        elif s >= 60:
            dist["60-79"] += 1
        elif s >= 40:
            dist["40-59"] += 1
        else:
            dist["0-39"] += 1

    lines = [
        "# Qualification Report — Dubai Real Estate Prospects",
        "",
        f"**Date:** {today()}  ",
        f"**Prospects scored:** {len(results)}  ",
        f"**ICP threshold:** 80/100  ",
        f"**Scored with audit data:** {sum(1 for r in results if r['audit_status'] == 'ok')}  ",
        "",
        "## Score distribution",
        "",
        "| Band | Count |",
        "|---|---|",
    ]
    for band in ("80-100", "60-79", "40-59", "0-39"):
        lines.append(f"| {band} | {dist.get(band, 0)} |")
    lines += [
        "",
        f"- **≥80 (ICP-qualified pending verification):** {len(qualified)}",
        f"- **60–79 (needs verification):** {len(needs)}",
        f"- **<60 (rejected/low score):** {len(rejected)}",
        "",
        "## Important limitations",
        "",
        "- Scores use only observed public data (website audit + prospect record + optional signals).",
        "- **Email verification is pending** (no verification provider configured). `email_verification_status` is `pending_no_provider`.",
        "- **Contact eligibility and suppression**: local CRM suppression is empty; full suppression/eligibility review must be completed before any send.",
        "- **No campaign is approved.** Scoring alone does not authorize outreach.",
        "- Social media scoring uses links/signals observed on the website only; Instagram/LinkedIn activity was not scraped (terms + no scraping).",
        "",
        "## Top 25 by ICP score",
        "",
        "| Rank | Prospect ID | Company | Score | Status | Public email | Website | Key observed gaps |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(results[:25], 1):
        lines.append(
            f"| {i} | {r['prospect_id']} | {r['company_name']} | {r['icp_score']} | {r['qualification_status']} | "
            f"{r['public_email'] or '—'} | {r['website'] or '—'} | {r['opportunity_flags'] or '—'} |"
        )
    lines += [
        "",
        "## Scoring method",
        "",
        "See `config/icp.json` and `data/prospects/qualified.csv` (`score_evidence` column contains per-criterion reasons).",
        "",
    ]
    ensure_dir(REPORTS_DIR)
    with open(args.report, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    log_action("qualify.run", f"scored={len(results)} ge80={len(qualified)} needs={len(needs)} rejected={len(rejected)}")
    print(f"Scored {len(results)} prospects: >=80: {len(qualified)}, 60-79: {len(needs)}, <60: {len(rejected)}")
    print(f"Wrote {args.out_qualified} and {args.out_rejected}")
    print(f"Report: {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
