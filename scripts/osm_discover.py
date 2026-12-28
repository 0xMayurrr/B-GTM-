#!/usr/bin/env python3
"""Free business discovery via OpenStreetMap Overpass API (no API key required).

Data attribution: © OpenStreetMap contributors (ODbL).

Example:
    python scripts/osm_discover.py --city Dubai --country UAE --query "real estate agency" --max-results 25
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.integrations.osm import discover  # noqa: E402
from common import PROSPECTS_DIR, ensure_dir, log_action, normalize_domain, read_csv, today, write_csv  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Free OpenStreetMap business discovery (no API key)")
    parser.add_argument("--query", default="real estate agency")
    parser.add_argument("--city", default="Dubai")
    parser.add_argument("--country", default="UAE")
    parser.add_argument("--max-results", type=int, default=25)
    parser.add_argument("--include-no-website", action="store_true")
    parser.add_argument("--out", default=str(PROSPECTS_DIR / "prospects.csv"))
    args = parser.parse_args()

    rows, err = discover(
        args.query,
        args.country,
        args.city,
        max_results=args.max_results,
        require_website=not args.include_no_website,
    )
    if err:
        print(f"ERROR: {err}", file=sys.stderr)
        return 1

    out_path = Path(args.out)
    ensure_dir(out_path.parent)
    existing = read_csv(out_path)
    seen = {normalize_domain(r.get("website", "")) for r in existing if r.get("website")}
    seen_names = {(r.get("company_name") or "").strip().lower() for r in existing}

    added = 0
    for r in rows:
        dom = normalize_domain(r.get("website", ""))
        name_key = (r.get("company_name") or "").strip().lower()
        if (dom and dom in seen) or (name_key and name_key in seen_names):
            continue
        existing.append(
            {
                "prospect_id": f"OSM-{len(existing) + 1:03d}",
                "company_name": r["company_name"],
                "website": r["website"],
                "country": r["country"],
                "city": r["city"],
                "area": r["area"],
                "industry": r["industry"],
                "segment": r["segment"],
                "phone": r["phone"],
                "source_urls": ";".join(r["source_urls"]),
                "notes": f"Discovered via OpenStreetMap Overpass on {today()} (ODbL)",
            }
        )
        if dom:
            seen.add(dom)
        seen_names.add(name_key)
        added += 1

    if existing:
        fieldnames = list(existing[0].keys())
        for r in existing:
            for k in r.keys():
                if k not in fieldnames:
                    fieldnames.append(k)
        write_csv(out_path, existing, fieldnames)

    log_action("osm.discover", f"query={args.query!r} city={args.city!r} found={len(rows)} added={added}")
    print(f"Found {len(rows)} businesses via OpenStreetMap. Added {added} new rows to {out_path}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
