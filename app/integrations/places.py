"""Google Places API (New) discovery wrapper."""
from __future__ import annotations

import os
import time
from typing import Any

import requests

import places_discover as pd  # type: ignore


def discover(query: str, country: str, city: str, max_results: int = 20) -> tuple[list[dict[str, Any]], str]:
    api_key = os.getenv("GOOGLE_MAPS_API_KEY", "").strip()
    if not api_key:
        return [], "GOOGLE_MAPS_API_KEY missing; compliant discovery unavailable."

    limit = max(1, min(60, int(max_results)))
    results: list[dict[str, Any]] = []
    token: str | None = None
    region_code = "AE" if country.upper() in ("UAE", "UNITED ARAB EMIRATES") else ""
    try:
        while len(results) < limit:
            body: dict[str, Any] = {
                "textQuery": query,
                "pageSize": min(20, limit - len(results)),
                "languageCode": "en",
            }
            if region_code:
                body["regionCode"] = region_code
            if city.lower() == "dubai" and region_code == "AE":
                body["locationBias"] = {"circle": {"center": pd.DUBAI_CENTER, "radius": pd.DEFAULT_RADIUS_M}}
            if token:
                body["pageToken"] = token
            resp = requests.post(
                pd.BASE_URL,
                headers={
                    "Content-Type": "application/json",
                    "X-Goog-Api-Key": api_key,
                    "X-Goog-FieldMask": pd.FIELD_MASK,
                },
                json=body,
                timeout=30,
            )
            if resp.status_code != 200:
                raise RuntimeError(f"Places API error {resp.status_code}: {resp.text[:400]}")
            data = resp.json()
            places = data.get("places", []) or []
            for place in places:
                row = pd.to_row(place, query, pd.today())  # type: ignore[attr-defined]
                row["country"] = country
                row["city"] = city
                results.append(row)
            token = data.get("nextPageToken")
            if not token or not places:
                break
            time.sleep(1.0)
        return results[:limit], ""
    except Exception as exc:
        return [], f"Places API error: {exc}"
