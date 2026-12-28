#!/usr/bin/env python3
"""Local CSV CRM store for BUILDICY / ONEBOX (works without Google credentials).

Tabs follow config/crm-schema.json:
Prospects, Qualified, Outreach, Replies, Meetings, Clients, Suppression, Reports.

Examples:
    python scripts/crm_store.py init
    python scripts/crm_store.py sync-prospects
    python scripts/crm_store.py sync-tab --tab Qualified --input data/prospects/qualified.csv
    python scripts/crm_store.py update-stage --prospect-id OB-DXB-RE-0001 --stage Audited
    python scripts/crm_store.py suppress --email x@example.com --reason opt_out
    python scripts/crm_store.py check --email x@example.com
    python scripts/crm_store.py stats
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (  # noqa: E402
    CRM_DIR,
    CRM_SCHEMA_PATH,
    PROSPECTS_DIR,
    ensure_dir,
    load_config,
    log_action,
    normalize_domain,
    normalize_email,
    normalize_name,
    normalize_phone,
    now_iso,
    read_csv,
    read_json,
    today,
    write_csv,
)


def schema_tabs() -> dict[str, list[str]]:
    schema = load_config("crm-schema.json")
    return {tab: info["columns"] for tab, info in schema.get("tabs", {}).items()}


def tab_path(tab: str) -> Path:
    return CRM_DIR / f"{tab}.csv"


def ensure_crm() -> None:
    ensure_dir(CRM_DIR)
    for tab, cols in schema_tabs().items():
        p = tab_path(tab)
        if not p.exists():
            write_csv(p, [], fieldnames=cols)


def load_tab(tab: str) -> list[dict[str, str]]:
    ensure_crm()
    cols = schema_tabs().get(tab, [])
    rows = read_csv(tab_path(tab))
    if cols:
        for row in rows:
            for col in cols:
                row.setdefault(col, "")
    return rows


def save_tab(tab: str, rows: list[dict[str, Any]]) -> None:
    cols = schema_tabs().get(tab, [])
    write_csv(tab_path(tab), rows, fieldnames=cols)


def _next_id(rows: list[dict[str, str]], field: str, prefix: str, width: int = 4) -> str:
    highest = 0
    for row in rows:
        val = row.get(field, "")
        m = re.match(rf"^{re.escape(prefix)}(\d+)$", str(val))
        if m:
            highest = max(highest, int(m.group(1)))
    return f"{prefix}{highest + 1:0{width}d}"


def prospect_key(row: dict[str, Any]) -> str:
    return normalize_domain(row.get("website")) or normalize_name(row.get("company_name"))


def dedupe_key(row: dict[str, Any]) -> tuple[str, str, str]:
    return (
        normalize_domain(row.get("website")),
        normalize_phone(row.get("phone") or row.get("whatsapp")),
        normalize_name(row.get("company_name")),
    )


def sync_prospects(merge: bool = True) -> int:
    """Copy data/prospects/prospects.csv into the Prospects tab with dedupe."""
    ensure_crm()
    src = read_csv(PROSPECTS_DIR / "prospects.csv")
    existing = load_tab("Prospects")
    existing_keys = {k for k in (dedupe_key(r) for r in existing) if any(k)}
    existing_ids = {r.get("prospect_id") for r in existing}
    added = 0
    updated = 0
    by_key = {dedupe_key(r): r for r in existing}
    for row in src:
        key = dedupe_key(row)
        if not any(key):
            continue
        pid = row.get("prospect_id") or ""
        if pid and pid in existing_ids:
            if merge:
                by_key[key].update({k: v for k, v in row.items() if v not in (None, "")})
                updated += 1
            continue
        if key in existing_keys:
            if merge:
                by_key[key].update({k: v for k, v in row.items() if v not in (None, "")})
                updated += 1
            continue
        if not pid:
            pid = _next_id(existing, "prospect_id", "OB-DXB-RE-")
        row = dict(row)
        row["prospect_id"] = pid
        row.setdefault("stage", "Sourced")
        row.setdefault("created_at", now_iso())
        row["updated_at"] = now_iso()
        existing.append(row)
        existing_keys.add(key)
        existing_ids.add(pid)
        by_key[key] = row
        added += 1
    save_tab("Prospects", existing)
    log_action("crm.sync_prospects", f"added={added} updated={updated} total={len(existing)}")
    print(f"Prospects synced: added={added}, updated={updated}, total={len(existing)}")
    return added


def sync_tab(tab: str, input_path: str, replace: bool = False) -> int:
    ensure_crm()
    if tab not in schema_tabs():
        raise SystemExit(f"Unknown tab '{tab}'. Valid tabs: {', '.join(schema_tabs())}")
    rows = read_csv(input_path)
    cols = schema_tabs()[tab]
    if replace:
        out = rows
    else:
        existing = load_tab(tab)
        if tab == "Prospects":
            out = rows  # full replace is typical for prospect master
        else:
            key_field = "prospect_id" if "prospect_id" in cols else cols[0]
            existing_map = {str(r.get(key_field, "")): r for r in existing}
            for r in rows:
                existing_map[str(r.get(key_field, ""))] = {**existing_map.get(str(r.get(key_field, "")), {}), **r}
            out = list(existing_map.values())
    save_tab(tab, out)
    log_action("crm.sync_tab", f"tab={tab} rows={len(out)} input={input_path}")
    print(f"{tab}: wrote {len(out)} rows")
    return len(out)


def update_stage(prospect_id: str, stage: str) -> bool:
    rows = load_tab("Prospects")
    found = False
    for row in rows:
        if row.get("prospect_id") == prospect_id:
            row["stage"] = stage
            row["updated_at"] = now_iso()
            found = True
    if found:
        save_tab("Prospects", rows)
        log_action("crm.update_stage", f"{prospect_id} -> {stage}")
    print(f"Updated {prospect_id} -> {stage}" if found else f"Prospect {prospect_id} not found")
    return found


def suppress(email: str | None, domain: str | None, reason: str, prospect_id: str = "", notes: str = "", added_by: str = "human") -> None:
    rows = load_tab("Suppression")
    target = (normalize_email(email) or normalize_domain(domain)).strip()
    if not target:
        raise SystemExit("Provide --email or --domain")
    for row in rows:
        if str(row.get("email_or_domain", "")).lower() == target:
            print(f"Already suppressed: {target}")
            return
    rows.append(
        {
            "email_or_domain": target,
            "prospect_id": prospect_id,
            "company_name": "",
            "reason": reason,
            "source": "local",
            "date_added": today(),
            "added_by": added_by,
            "notes": notes,
        }
    )
    save_tab("Suppression", rows)
    log_action("crm.suppress", f"{target} reason={reason}")


def check_suppressed(email: str | None, domain: str | None) -> bool:
    rows = load_tab("Suppression")
    e = normalize_email(email)
    d = normalize_domain(domain)
    for row in rows:
        val = str(row.get("email_or_domain", "")).strip().lower()
        if not val:
            continue
        if e and val == e:
            return True
        if d and (val == d or val == f"@{d}" or d.endswith("." + val.lstrip("@"))):
            return True
        if d and "@" in val and val.split("@", 1)[1] == d:
            return True
    return False


def stats() -> dict[str, int]:
    ensure_crm()
    out = {}
    for tab in schema_tabs():
        out[tab] = len(read_csv(tab_path(tab)))
    # Count stages in Prospects
    rows = read_csv(tab_path("Prospects"))
    stages: dict[str, int] = {}
    for row in rows:
        s = row.get("stage") or "Sourced"
        stages[s] = stages.get(s, 0) + 1
    out["_stages"] = stages  # type: ignore[assignment]
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Local CSV CRM store")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Create the 8 local CRM CSV tabs")
    p_sync = sub.add_parser("sync-prospects", help="Sync data/prospects/prospects.csv into Prospects tab")
    p_sync.add_argument("--no-merge", action="store_true")
    p_tab = sub.add_parser("sync-tab", help="Sync a CSV into a CRM tab")
    p_tab.add_argument("--tab", required=True)
    p_tab.add_argument("--input", required=True)
    p_tab.add_argument("--replace", action="store_true")
    p_stage = sub.add_parser("update-stage", help="Update a prospect stage")
    p_stage.add_argument("--prospect-id", required=True)
    p_stage.add_argument("--stage", required=True)
    p_sup = sub.add_parser("suppress", help="Add an email/domain to suppression")
    p_sup.add_argument("--email")
    p_sup.add_argument("--domain")
    p_sup.add_argument("--reason", default="manual")
    p_sup.add_argument("--prospect-id", default="")
    p_sup.add_argument("--notes", default="")
    p_chk = sub.add_parser("check", help="Check if an email/domain is suppressed")
    p_chk.add_argument("--email")
    p_chk.add_argument("--domain")
    sub.add_parser("stats", help="Show row counts per tab")

    args = parser.parse_args()
    if args.command == "init":
        ensure_crm()
        print("CRM tabs ready in data/crm/: " + ", ".join(f"{t}.csv" for t in schema_tabs()))
        log_action("crm.init", "tabs created/verified")
        return 0
    if args.command == "sync-prospects":
        sync_prospects(merge=not args.no_merge)
        return 0
    if args.command == "sync-tab":
        sync_tab(args.tab, args.input, replace=args.replace)
        return 0
    if args.command == "update-stage":
        return 0 if update_stage(args.prospect_id, args.stage) else 1
    if args.command == "suppress":
        suppress(args.email, args.domain, args.reason, args.prospect_id, args.notes)
        return 0
    if args.command == "check":
        suppressed = check_suppressed(args.email, args.domain)
        print("SUPPRESSED" if suppressed else "CLEAR")
        return 1 if suppressed else 0
    if args.command == "stats":
        s = stats()
        for k, v in s.items():
            if k == "_stages":
                print("  stages:")
                for stage, count in sorted(v.items()):
                    print(f"    {stage}: {count}")
            else:
                print(f"  {k}: {v}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
