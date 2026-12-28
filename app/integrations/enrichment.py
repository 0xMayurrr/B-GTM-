"""Contact enrichment adapters for Apollo.io, Lusha, and Snov.io.

Safety & compliance:
- Reads keys from environment only; never logs or returns secrets.
- Fails closed cleanly when credentials are missing (`PENDING`).
- Never fabricates contacts, titles, emails, or LinkedIn URLs.
"""
from __future__ import annotations

import os
from typing import Any

import requests


def apollo_configured() -> bool:
    return bool(os.getenv("APOLLO_API_KEY", "").strip())


def lusha_configured() -> bool:
    return bool(os.getenv("LUSHA_API_KEY", "").strip())


def snov_configured() -> bool:
    return bool(os.getenv("SNOV_CLIENT_ID", "").strip() and os.getenv("SNOV_CLIENT_SECRET", "").strip())


def apollo_find_decision_maker(domain: str, company_name: str = "", timeout: int = 15) -> dict[str, Any] | None:
    """Lookup one decision-maker (Founder/CEO/Owner/Director) via Apollo.io API."""
    key = os.getenv("APOLLO_API_KEY", "").strip()
    dom = str(domain or "").strip().lower()
    if not key or not dom:
        return None
    try:
        resp = requests.post(
            "https://api.apollo.io/api/v1/mixed_people/search",
            headers={"X-Api-Key": key, "Content-Type": "application/json"},
            json={
                "q_organization_domains": dom,
                "person_titles": ["founder", "co-founder", "owner", "ceo", "managing director", "director", "head of marketing"],
                "page": 1,
                "per_page": 3,
            },
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None
        people = (resp.json() or {}).get("people") or []
        if not people:
            return None
        p = people[0]
        name = f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
        title = str(p.get("title") or "").strip()
        email = str(p.get("email") or "").strip().lower()
        linkedin = str(p.get("linkedin_url") or "").strip()
        return {
            "source": "apollo",
            "name": name,
            "title": title,
            "email": email if "@" in email and "email_not_unlocked" not in email else "",
            "linkedin_url": linkedin,
            "source_url": linkedin or f"https://app.apollo.io/#/organizations/{dom}",
        }
    except Exception:
        return None


def _snov_token(timeout: int = 12) -> str:
    cid = os.getenv("SNOV_CLIENT_ID", "").strip()
    secret = os.getenv("SNOV_CLIENT_SECRET", "").strip()
    if not cid or not secret:
        return ""
    try:
        resp = requests.post(
            "https://api.snov.io/v1/oauth/access_token",
            data={"grant_type": "client_credentials", "client_id": cid, "client_secret": secret},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return ""
        return str((resp.json() or {}).get("access_token") or "")
    except Exception:
        return ""


def snov_domain_emails(domain: str, limit: int = 3, timeout: int = 15) -> list[dict[str, Any]]:
    """Find business emails for a domain via Snov.io API."""
    dom = str(domain or "").strip().lower()
    if not snov_configured() or not dom:
        return []
    token = _snov_token(timeout=timeout)
    if not token:
        return []
    try:
        resp = requests.get(
            "https://api.snov.io/v2/domain-emails-with-info",
            params={"domain": dom, "type": "all", "limit": max(1, min(10, int(limit)))},
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return []
        emails = (resp.json() or {}).get("emails") or []
        out: list[dict[str, Any]] = []
        for e in emails:
            addr = str(e.get("email") or "").strip().lower()
            if "@" not in addr:
                continue
            out.append(
                {
                    "source": "snov",
                    "email": addr,
                    "name": f"{e.get('firstName', '')} {e.get('lastName', '')}".strip(),
                    "title": str(e.get("position") or "").strip(),
                    "source_url": f"https://app.snov.io/domain-search?name={dom}",
                }
            )
        return out
    except Exception:
        return []


def lusha_enrich_contact(domain: str, company_name: str = "", timeout: int = 15) -> dict[str, Any] | None:
    """Lookup company contact details via Lusha API."""
    key = os.getenv("LUSHA_API_KEY", "").strip()
    dom = str(domain or "").strip().lower()
    if not key or not dom:
        return None
    try:
        resp = requests.get(
            "https://api.lusha.com/v2/company",
            headers={"api_key": key},
            params={"domain": dom},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None
        data = (resp.json() or {}).get("data") or {}
        if not data:
            return None
        return {
            "source": "lusha",
            "company_name": str(data.get("name") or company_name),
            "website": str(data.get("website") or f"https://{dom}"),
            "industry": str(data.get("industry") or ""),
            "linkedin_url": str((data.get("social") or {}).get("linkedin") or ""),
            "source_url": f"https://dashboard.lusha.com/companies/{dom}",
        }
    except Exception:
        return None


def status_summary() -> dict[str, bool]:
    return {
        "apollo": apollo_configured(),
        "lusha": lusha_configured(),
        "snov": snov_configured(),
    }
