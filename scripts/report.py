#!/usr/bin/env python3
"""Generate a daily/weekly pipeline report from the local CSV CRM.

Example:
    python scripts/report.py --period daily
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (  # noqa: E402
    APPROVED_DIR,
    CRM_DIR,
    DRAFTS_DIR,
    PROSPECTS_DIR,
    REPORTS_DIR,
    SENT_DIR,
    ensure_dir,
    load_config,
    load_env,
    log_action,
    read_csv,
    today,
)


def _count(stage: str, tab: str = "Outreach") -> int:
    return sum(1 for r in read_csv(CRM_DIR / f"{tab}.csv") if str(r.get("stage", "")).strip().lower() == stage)


def main() -> int:
    load_env()
    parser = argparse.ArgumentParser(description="Pipeline report")
    parser.add_argument("--period", choices=["daily", "weekly"], default="daily")
    args = parser.parse_args()

    stamp = today()
    prospects = read_csv(PROSPECTS_DIR / "prospects.csv")
    qualified = read_csv(PROSPECTS_DIR / "qualified.csv")
    rejected = read_csv(PROSPECTS_DIR / "rejected.csv")
    outreach = read_csv(CRM_DIR / "Outreach.csv")
    replies = read_csv(CRM_DIR / "Replies.csv")
    meetings = read_csv(CRM_DIR / "Meetings.csv")
    clients = read_csv(CRM_DIR / "Clients.csv")
    suppression = read_csv(CRM_DIR / "Suppression.csv")
    drafts = list(DRAFTS_DIR.glob("*.md")) + list(DRAFTS_DIR.glob("*.json")) if DRAFTS_DIR.exists() else []
    approvals = list(APPROVED_DIR.glob("*.json")) if APPROVED_DIR.exists() else []
    sent_logs = list(SENT_DIR.glob("*")) if SENT_DIR.exists() else []
    policy = load_config("campaign-policy.json") or {}

    now = datetime.now(timezone.utc)
    if args.period == "weekly":
        since = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    else:
        since = stamp

    lines: list[str] = []
    lines.append(f"# BUILDICY / ONEBOX — {args.period.title()} Pipeline Report ({stamp})")
    lines.append("")
    lines.append("## Funnel snapshot")
    lines.append("")
    lines.append("| Stage | Count |")
    lines.append("|---|---|")
    lines.append(f"| Prospects discovered | {len(prospects)} |")
    lines.append(f"| Qualified (ICP >= {policy.get('limits', {}).get('min_icp_score', 80)}) | {len(qualified)} |")
    lines.append(f"| Rejected | {len(rejected)} |")
    lines.append(f"| Outreach drafts (files) | {len(drafts)} |")
    lines.append(f"| Approved campaigns | {len(approvals)} |")
    lines.append(f"| Outreach records | {len(outreach)} |")
    lines.append(f"| Sent (log files/rows) | {len(sent_logs)} |")
    lines.append(f"| Replies | {len(replies)} |")
    lines.append(f"| Meetings | {len(meetings)} |")
    lines.append(f"| Clients | {len(clients)} |")
    lines.append(f"| Suppression list | {len(suppression)} |")
    lines.append("")
    lines.append("## Outreach stages")
    lines.append("")
    stages = Counter(str(r.get("stage", "unknown")).strip() or "unknown" for r in outreach)
    if stages:
        lines.append("| Stage | Count |")
        lines.append("|---|---|")
        for stage, count in stages.most_common():
            lines.append(f"| {stage} | {count} |")
    else:
        lines.append("No outreach records yet (no campaign approved; nothing sent).")
    lines.append("")
    lines.append("## Qualified pipelines")
    lines.append("")
    lines.append(f"- Qualified list: `data/prospects/qualified.csv` ({len(qualified)} rows)")
    if qualified:
        lines.append("")
        lines.append("| Prospect ID | Company | ICP | Message angle |")
        lines.append("|---|---|---|---|")
        top = sorted(qualified, key=lambda r: int(float(r.get("icp_score", 0) or 0)), reverse=True)[:10]
        for r in top:
            lines.append(f"| {r.get('prospect_id', '')} | {r.get('company_name', '')} | {r.get('icp_score', '')} | {r.get('message_angle', '')} |")
    lines.append("")
    lines.append("## Compliance / readiness")
    lines.append("")
    lines.append("- Sending policy: daily limit 20, min ICP 80, signed approval required.")
    lines.append("- No emails sent unless a signed approval record passes `approval_controller.py` and `sending_controller.py`.")
    lines.append("- Note: email verification provider and sending credentials remain PENDING until supplied by the human.")
    lines.append("")
    lines.append(f"_Window: since {since} (UTC). Generated automatically._")
    lines.append("")

    ensure_dir(REPORTS_DIR)
    filename = f"{args.period}-report-{stamp}.md"
    out = REPORTS_DIR / filename
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"Report written: reports/{filename}")
    log_action("report.generated", f"period={args.period} file={filename}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
