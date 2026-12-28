"""Free OpenStreetMap (Overpass API) business discovery — no API key required.

Data attribution: © OpenStreetMap contributors (ODbL).
Respects public Overpass rate limits with a descriptive User-Agent and timeout.
"""
from __future__ import annotations

from typing import Any

import requests

from common import normalize_domain

from .filters import is_big_chain_or_skip

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "BUILDICY-ONEBOX-GTM/1.0 (https://buildicy.com; hello@buildicy.com)"

# Fast built-in bounding boxes (south, west, north, east) for common target cities.
CITY_BBOXES: dict[str, tuple[float, float, float, float]] = {
    "dubai": (24.90, 54.95, 25.38, 55.58),
    "abu dhabi": (24.30, 54.25, 24.60, 54.75),
    "sharjah": (25.25, 55.34, 25.43, 55.56),
    "london": (51.28, -0.51, 51.69, 0.33),
    "sydney": (-34.12, 150.52, -33.58, 151.34),
    "new york": (40.49, -74.26, 40.92, -73.70),
    "singapore": (1.16, 103.60, 1.48, 104.05),
    "toronto": (43.58, -79.64, 43.86, -79.12),
    "chennai": (12.88, 80.12, 13.23, 80.33),
    "bengaluru": (12.83, 77.46, 13.14, 77.78),
    "mumbai": (18.89, 72.77, 19.27, 72.99),
    "delhi": (28.40, 76.84, 28.88, 77.35),
    "hyderabad": (17.28, 78.30, 17.56, 78.60),
}


def _resolve_bbox(city: str, country: str) -> tuple[float, float, float, float] | None:
    key = (city or "").strip().lower()
    if key in CITY_BBOXES:
        return CITY_BBOXES[key]
    query = ", ".join(p for p in [city, country] if p).strip()
    if not query:
        return None
    try:
        resp = requests.get(
            NOMINATIM_URL,
            params={"q": query, "format": "jsonv2", "limit": 1},
            headers={"User-Agent": USER_AGENT},
            timeout=15,
        )
        if resp.status_code != 200:
            return None
        hits = resp.json() or []
        if not hits or "boundingbox" not in hits[0]:
            return None
        s, n, w, e = (float(x) for x in hits[0]["boundingbox"])
        return (s, w, n, e)
    except Exception:
        return None


def _office_filters(niche: str) -> list[str]:
    low = (niche or "").lower()
    if any(k in low for k in ("real estate", "property", "realty", "brokerage", "estate", "homes", "housing")):
        return ['["office"="estate_agent"]', '["office"="property_management"]']
    if any(k in low for k in ("bake", "bakery", "cake", "pastry", "dessert", "sweet", "confection")):
        return ['["shop"="bakery"]', '["shop"="pastry"]', '["shop"="confectionery"]', '["amenity"="cafe"]']
    if any(k in low for k in ("fashion", "apparel", "clothing", "boutique", "jewel", "retail", "store", "e-commerce", "ecommerce", "d2c")):
        return ['["shop"="clothes"]', '["shop"="boutique"]', '["shop"="fashion"]', '["shop"="jewelry"]']
    if any(k in low for k in ("hotel", "hospitality", "resort", "travel", "nightlife", "venue")):
        return ['["tourism"="hotel"]', '["tourism"="guest_house"]', '["amenity"="bar"]']
    if any(k in low for k in ("restaurant", "cafe", "food", "catering", "kitchen")):
        return ['["amenity"="restaurant"]', '["amenity"="cafe"]', '["amenity"="fast_food"]']
    if any(k in low for k in ("clinic", "dental", "medical", "hospital", "doctor", "wellness")):
        return ['["amenity"="clinic"]', '["amenity"="dentist"]', '["amenity"="doctors"]']
    if any(k in low for k in ("salon", "spa", "beauty", "gym", "fitness", "yoga")):
        return ['["shop"="beauty"]', '["shop"="hairdresser"]', '["leisure"="fitness_centre"]']
    if any(k in low for k in ("software", "saas", "tech", "it ", "agency", "marketing", "consulting")):
        return ['["office"="company"]', '["office"="it"]']
    return ['["office"="company"]', '["shop"="boutique"]', '["amenity"="restaurant"]']


def discover(
    query: str,
    country: str,
    city: str,
    max_results: int = 20,
    require_website: bool = True,
) -> tuple[list[dict[str, Any]], str]:
    """Query OpenStreetMap Overpass API for businesses matching query in city/country."""
    bbox = _resolve_bbox(city, country)
    if not bbox:
        return [], f"OpenStreetMap: could not resolve bounding box for '{city}, {country}'."

    south, west, north, east = bbox
    limit = max(1, min(100, int(max_results)))
    clauses = []
    for flt in _office_filters(query):
        clauses.append(f'  node{flt}["name"]({south},{west},{north},{east});')
        clauses.append(f'  way{flt}["name"]({south},{west},{north},{east});')

    overpass_query = (
        "[out:json][timeout:30];\n"
        "(\n"
        + "\n".join(clauses)
        + "\n);\n"
        f"out tags center {max(limit * 8, 400)};"
    )

    try:
        resp = requests.post(
            OVERPASS_URL,
            data={"data": overpass_query},
            headers={"User-Agent": USER_AGENT},
            timeout=30,
        )
        if resp.status_code != 200:
            return [], f"OpenStreetMap Overpass error {resp.status_code}: {resp.text[:300]}"
        elements = (resp.json() or {}).get("elements", []) or []
    except Exception as exc:
        return [], f"OpenStreetMap Overpass error: {exc}"

    results: list[dict[str, Any]] = []
    seen_domains: set[str] = set()
    for el in elements:
        tags = el.get("tags") or {}
        name = (tags.get("name") or tags.get("name:en") or "").strip()
        if not name:
            continue
        website = (tags.get("website") or tags.get("contact:website") or tags.get("url") or "").strip()
        if require_website and not website:
            continue
        if website and not website.startswith(("http://", "https://")):
            website = "https://" + website
        domain = normalize_domain(website) if website else ""
        if is_big_chain_or_skip(name, domain):
            continue
        if domain and domain in seen_domains:
            continue
        if domain:
            seen_domains.add(domain)

        osm_type = el.get("type", "node")
        osm_id = el.get("id", "")
        osm_url = f"https://www.openstreetmap.org/{osm_type}/{osm_id}" if osm_id else ""
        phone = (tags.get("phone") or tags.get("contact:phone") or "").strip()
        area = (
            tags.get("addr:suburb")
            or tags.get("addr:district")
            or tags.get("addr:neighbourhood")
            or tags.get("addr:street")
            or ""
        ).strip()
        segment = (tags.get("office") or tags.get("amenity") or tags.get("tourism") or "").replace("_", " ").title()

        results.append(
            {
                "company_name": name,
                "website": website,
                "domain": domain,
                "country": country or "UAE",
                "city": city or "Dubai",
                "area": area,
                "industry": "Real Estate" if "estate" in segment.lower() or "property" in segment.lower() else segment,
                "segment": segment,
                "phone": phone,
                "source_urls": [u for u in (osm_url, website) if u],
                "research_notes": ["Discovered via free OpenStreetMap Overpass API (© OpenStreetMap contributors)"],
                "business_status": "OPERATIONAL",
                "attribution": "OpenStreetMap contributors (ODbL)",
            }
        )
        if len(results) >= limit:
            break

    return results, ""
