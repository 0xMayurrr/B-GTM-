#!/usr/bin/env python3
"""Discover Dubai real-estate businesses via Google Places API (New) Text Search.

Official endpoint: POST https://places.googleapis.com/v1/places:searchText
Requires: GOOGLE_MAPS_API_KEY

Google Maps Platform notes:
- Attribute results to Google Maps Platform and link to googleMapsUri.
- Store place_id; limit caching/display of other content per Google Maps Platform
  Terms (refresh stored non-ID fields regularly; research_date is recorded).
- Do not use results to build a resold database.

Examples:
    python scripts/places_discover.py --check
    python scripts/places_discover.py --query "real estate agency in Dubai" --max-results 60
    python scripts/places_discover.py --queries-file data/prospects/queries.txt --max-results 60
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import requests  # noqa: E402

from common import (  # noqa: E402
    PROSPECTS_DIR,
    ensure_dir,
    load_env,
    log_action,
    normalize_domain,
    today,
    write_csv,
    write_json,
)

BASE_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = ",".join(
    [
        "places.id",
        "places.displayName",
        "places.formattedAddress",
        "places.addressComponents",
        "places.websiteUri",
        "places.nationalPhoneNumber",
        "places.internationalPhoneNumber",
        "places.rating",
        "places.userRatingCount",
        "places.businessStatus",
        "places.googleMapsUri",
        "places.primaryTypeDisplayName",
        "nextPageToken",
    ]
)
DUBAI_CENTER = {"latitude": 25.2048, "longitude": 55.2708}
DEFAULT_RADIUS_M = 30000.0


def places_search(query: str, max_results: int, api_key: str) -> list[dict[str, Any]]:
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": FIELD_MASK,
    }
    results: list[dict[str, Any]] = []
    page_token: str | None = None
    while len(results) < max_results:
        page_size = min(20, max_results - len(results))
        body: dict[str, Any] = {
            "textQuery": query,
            "pageSize": page_size,
            "languageCode": "en",
            "regionCode": "AE",
            "locationBias": {
                "circle": {
                    "center": DUBAI_CENTER,
                    "radius": DEFAULT_RADIUS_M,
                }
            },
        }
        if page_token:
            body["pageToken"] = page_token
        resp = requests.post(BASE_URL, headers=headers, json=body, timeout=30)
        if resp.status_code != 200:
            raise RuntimeError(f"Places API error {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
        places = data.get("places", []) or []
        results.extend(places)
        page_token = data.get("nextPageToken")
        if not page_token or not places:
            break
        time.sleep(1.0)
    return results[:max_results]


def extract_area(address_components: list[dict[str, Any]] | None) -> str:
    if not address_components:
        return ""
    wanted = {"sublocality_level_1", "sublocality", "neighborhood", "locality", "administrative_area_level_2"}
    parts = []
    for comp in address_components:
        types = set(comp.get("types", []))
        if types & wanted:
            parts.append(comp.get("longText") or comp.get("shortText") or "")
    # Prefer neighborhood-like entries first, dedupe, keep it short.
    seen = []
    for p in parts:
        if p and p not in seen and p.lower() not in ("dubai", "united arab emirates"):
            seen.append(p)
    return "; ".join(seen[:2])


def to_row(place: dict[str, Any], query: str, research_date: str) -> dict[str, Any]:
    display = place.get("displayName") or {}
    name = display.get("text") if isinstance(display, dict) else str(display or "")
    website = place.get("websiteUri") or ""
    phone = place.get("nationalPhoneNumber") or place.get("internationalPhoneNumber") or ""
    maps_uri = place.get("googleMapsUri") or ""
    place_id = place.get("id") or ""
    if not maps_uri and place_id:
        maps_uri = f"https://www.google.com/maps/place/?q=place_id:{place_id}"
    return {
        "company_name": name,
        "country": "UAE",
        "city": "Dubai",
        "area": extract_area(place.get("addressComponents")),
        "industry": "Real Estate",
        "website": website,
        "domain": normalize_domain(website),
        "phone": phone,
        "google_maps_url": maps_uri,
        "google_place_id": place_id,
        "rating": place.get("rating", ""),
        "review_count": place.get("userRatingCount", ""),
        "business_status": place.get("businessStatus", ""),
        "primary_type": (place.get("primaryTypeDisplayName") or {}).get("text", "")
        if isinstance(place.get("primaryTypeDisplayName"), dict)
        else "",
        "source_urls": maps_uri,
        "source_query": query,
        "research_date": research_date,
        "verification_status": "google_places_listing",
        "attribution": "Google Maps Platform",
        "notes": "Discovered via Google Places API (New) Text Search; independent website verification required.",
    }


def main() -> int:
    load_env()
    parser = argparse.ArgumentParser(description="Google Places API (New) discovery")
    parser.add_argument("--check", action="store_true", help="Check whether GOOGLE_MAPS_API_KEY is configured")
    parser.add_argument("--query", action="append", help="Text query (repeatable), e.g. 'real estate agency in Dubai'")
    parser.add_argument("--queries-file", help="File with one query per line")
    parser.add_argument("--max-results", type=int, default=20, help="Max results per query (20-60; API caps pages)")
    parser.add_argument("--output", default=str(PROSPECTS_DIR / "places-raw.csv"))
    parser.add_argument("--json-output", default="")
    args = parser.parse_args()

    api_key = os.getenv("GOOGLE_MAPS_API_KEY", "").strip()
    if args.check or not (args.query or args.queries_file):
        if api_key:
            print("GOOGLE_MAPS_API_KEY: SET (run with --query to test the API)")
            return 0
        print("GOOGLE_MAPS_API_KEY: PENDING — get a key at https://console.cloud.google.com/ (enable 'Places API (New)')")
        print("Public web research can continue without this key; Places discovery is marked PENDING.")
        return 0

    if not api_key:
        print("ERROR: GOOGLE_MAPS_API_KEY is not set. Places discovery is PENDING.")
        return 2

    queries: list[str] = list(args.query or [])
    if args.queries_file:
        with open(args.queries_file, "r", encoding="utf-8") as fh:
            queries.extend([line.strip() for line in fh if line.strip() and not line.startswith("#")])
    if not queries:
        print("ERROR: no queries provided.")
        return 2

    max_results = max(1, min(60, args.max_results))
    research_date = today()
    rows: list[dict[str, Any]] = []
    seen_place_ids: set[str] = set()
    seen_domains: set[str] = set()
    for query in queries:
        print(f"Querying: {query} (max {max_results})")
        try:
            places = places_search(query, max_results, api_key)
        except Exception as exc:
            print(f"  FAILED: {exc}")
            log_action("places_discover.error", f"query={query!r} error={exc}")
            continue
        added = 0
        for place in places:
            row = to_row(place, query, research_date)
            pid = row["google_place_id"]
            domain = row["domain"]
            if pid and pid in seen_place_ids:
                continue
            if domain and domain in seen_domains:
                continue
            if pid:
                seen_place_ids.add(pid)
            if domain:
                seen_domains.add(domain)
            rows.append(row)
            added += 1
        print(f"  -> {len(places)} places returned, {added} new after dedupe")
        log_action("places_discover.query", f"query={query!r} returned={len(places)} added={added}")
        time.sleep(1.0)

    if not rows:
        print("No rows collected.")
        return 1

    ensure_dir(PROSPECTS_DIR)
    columns = list(rows[0].keys())
    write_csv(args.output, rows, fieldnames=columns)
    if args.json_output:
        write_json(args.json_output, rows)
    print(f"Wrote {len(rows)} rows to {args.output}")
    print("NEXT: verify these businesses independently (website, public contact, source URLs) before CRM import.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
