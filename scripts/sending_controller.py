#!/usr/bin/env python3
"""Pre-send gate for BUILDICY / ONEBOX campaigns. Fails closed.

Validates immediately before any import/send:
  1. Signed human approval record (HMAC + expiry + scope + limits)
  2. Protected config integrity (approval-lock.json)
  3. Per-lead eligibility: ICP >= min, verified contact, source evidence,
     suppression clear, contact eligibility, email verification, no duplicate
  4. Daily sending limit (policy + approval)

Default is --dry-run. --execute only imports eligible leads into the approved
Instantly campaign via the documented API (it never activates a campaign).

Examples:
    python scripts/sending_controller.py --campaign mission-001 --leads data/prospects/qualified.csv --dry-run
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (  # noqa: E402
    APPROVED_DIR,
    CRM_DIR,
    PROJECT_ROOT,
    load_config,
    load_env,
    log_action,
    normalize_domain,
    normalize_email,
    read_csv,
    today,
)
from approval_controller import validate_approval  # noqa: E402
from crm_store import check_suppressed  # noqa: E402

VERIFIED_VALUES = {"valid", "verified", "deliverable", "safe", "ok"}
ELIGIBLE_VALUES = {"eligible", "approved", "cleared", "ok"}


def find_approval(campaign_id: str, explicit: str | None = None) -> tuple[str | None, dict[str, Any] | None]:
    if explicit:
        from common import read_json

        return explicit, read_json(explicit, default=None)
    # exact file first
    candidate = APPROVED_DIR / f"{campaign_id}.json"
    if candidate.exists():
        from common import read_json

        return str(candidate), read_json(candidate, default=None)
    return None, None


def count_sent_today() -> int:
    sent_log = PROJECT_ROOT / "campaigns" / "sent" / "sent-log.csv"
    count = 0
    if sent_log.exists():
        for row in read_csv(sent_log):
            if str(row.get("sent_at", "")).startswith(today()):
                count += 1
    outreach = CRM_DIR / "Outreach.csv"
    if outreach.exists():
        for row in read_csv(outreach):
            if str(row.get("sent_at", "")).startswith(today()):
                count += 1
    return count


def evaluate_leads(leads_path: str, policy: dict[str, Any]) -> tuple[list[dict[str, Any]], Counter]:
    min_icp = int(policy.get("limits", {}).get("min_icp_score", 80))
    prospects = {}
    for row in read_csv(PROJECT_ROOT / "data" / "prospects" / "prospects.csv"):
        if row.get("prospect_id"):
            prospects[row["prospect_id"]] = row
    leads = read_csv(leads_path)
    eligible: list[dict[str, Any]] = []
    blockers = Counter()
    seen_emails: set[str] = set()
    seen_companies: set[str] = set()
    for lead in leads:
        pid = lead.get("prospect_id", "")
        reasons: list[str] = []
        try:
            score = int(float(lead.get("icp_score", 0) or 0))
        except Exception:
            score = 0
        if score < min_icp:
            reasons.append("icp_below_min")
        email = normalize_email(lead.get("public_email"))
        if not email:
            reasons.append("no_verified_contact_email")
        if not (lead.get("email_source_url") or "").strip():
            reasons.append("no_email_source_url")
        prospect = prospects.get(pid, {})
        if not ((prospect.get("source_urls") or "").strip() or (lead.get("website") or "").strip()):
            reasons.append("no_source_evidence")
        if str(lead.get("suppression_check_status", "")).lower() == "suppressed" or check_suppressed(email, normalize_domain(lead.get("website"))):
            reasons.append("suppressed")
        if str(lead.get("contact_eligibility_status", "")).lower() not in ELIGIBLE_VALUES:
            reasons.append("contact_eligibility_pending")
        if str(lead.get("email_verification_status", "")).lower() not in VERIFIED_VALUES:
            reasons.append("email_verification_pending")
        if str(lead.get("qualification_status", "")).lower().startswith("rejected"):
            reasons.append("rejected")
        if email and email in seen_emails:
            reasons.append("duplicate_email")
        if pid and pid in seen_companies:
            reasons.append("duplicate_company")
        if reasons:
            blockers.update(reasons)
            continue
        seen_emails.add(email)
        seen_companies.add(pid)
        eligible.append(lead)
    return eligible, blockers


def main() -> int:
    load_env()
    parser = argparse.ArgumentParser(description="Pre-send gate (dry-run by default)")
    parser.add_argument("--campaign", required=True, help="Campaign ID (matches approval record)")
    parser.add_argument("--approval", help="Path to signed approval record JSON")
    parser.add_argument("--leads", default=str(PROJECT_ROOT / "data" / "prospects" / "qualified.csv"))
    parser.add_argument("--dry-run", action="store_true", default=True)
    parser.add_argument("--execute", action="store_true", help="Import eligible leads to the approved Instantly campaign")
    args = parser.parse_args()

    policy = load_config("campaign-policy.json") or {}
    approval_path, record = find_approval(args.campaign, args.approval)
    print(f"Campaign: {args.campaign}")
    if not record:
        print(f"BLOCKED: no signed approval record found at campaigns/approved/{args.campaign}.json")
        print("No leads eligible. No messages sent.")
        log_action("sending_controller.blocked", f"campaign={args.campaign} reason=no_approval_record")
        return 1
    valid, errors, record = validate_approval(approval_path or record, policy)
    if record.get("campaign_id") != args.campaign:
        valid = False
        errors.append(f"campaign_id mismatch: record={record.get('campaign_id')} arg={args.campaign}")
    if not valid:
        print("BLOCKED: approval validation failed:")
        for e in errors:
            print("  -", e)
        print("No leads eligible. No messages sent.")
        log_action("sending_controller.blocked", f"campaign={args.campaign} errors={len(errors)}")
        return 1

    print(f"Approval: VALID (expires {record.get('expiry_date')}, signed by {record.get('approval_identity')})")
    eligible, blockers = evaluate_leads(args.leads, policy)
    policy_limit = int(policy.get("limits", {}).get("daily_sending_limit", 20))
    approval_limit = int(record.get("daily_sending_limit", 0) or 0)
    effective_limit = min(policy_limit, approval_limit) if approval_limit > 0 else 0
    sent_today = count_sent_today()
    remaining = max(0, effective_limit - sent_today)
    print(f"Leads evaluated: {len(read_csv(args.leads))} | eligible: {len(eligible)} | blocked: {sum(blockers.values())}")
    print(f"Daily limit: min(policy {policy_limit}, approval {approval_limit}) = {effective_limit}; sent today: {sent_today}; remaining: {remaining}")
    if blockers:
        print("Top blockers:")
        for reason, count in blockers.most_common():
            print(f"  - {reason}: {count}")
    to_import = eligible[:remaining]
    print(f"Leads that would be imported/queued: {len(to_import)}")
    if args.dry_run or not args.execute:
        print("DRY RUN — no changes made, no leads imported, no messages sent.")
        log_action("sending_controller.dry_run", f"campaign={args.campaign} eligible={len(eligible)} remaining={remaining}")
        return 0

    # Execute path (only reached with valid signed approval + all checks + --execute)
    if not to_import:
        print("Nothing to import (0 eligible leads within daily limit).")
        return 1
    api_key = os.getenv("INSTANTLY_API_KEY", "").strip()
    instantly_campaign_id = record.get("approved_instantly_campaign_id", "").strip()
    if not api_key:
        print("BLOCKED: INSTANTLY_API_KEY is not set.")
        return 1
    if not instantly_campaign_id:
        print("BLOCKED: approval record must contain approved_instantly_campaign_id.")
        return 1
    try:
        from instantly_client import add_leads_to_campaign

        result = add_leads_to_campaign(instantly_campaign_id, to_import)
        print(f"Imported {len(to_import)} leads to Instantly campaign {instantly_campaign_id}.")
        print(f"API response summary: {str(result)[:300]}")
        log_action("sending_controller.import", f"campaign={args.campaign} count={len(to_import)} instantly_campaign={instantly_campaign_id}")
    except Exception as exc:
        print(f"Import failed: {exc}")
        log_action("sending_controller.import_error", f"campaign={args.campaign} error={exc}")
        return 1
    print("NOTE: Campaign activation is a separate human action in Instantly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
