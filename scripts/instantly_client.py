#!/usr/bin/env python3
"""Minimal Instantly API v2 client for BUILDICY / ONEBOX.

Safety: this module never activates campaigns and never sends messages on its
own. It exposes read/check helpers and a lead-import helper that is only called
by sending_controller.py after a valid signed human approval.

Docs: https://developer.instantly.ai (API v2, https://api.instantly.ai)

Examples:
    python scripts/instantly_client.py --check
    python scripts/instantly_client.py --list-campaigns
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import load_env, log_action  # noqa: E402

BASE_URL = "https://api.instantly.ai"
API_KEY_ENV = "INSTANTLY_API_KEY"


class InstantlyError(RuntimeError):
    pass


def _api_key() -> str:
    return os.getenv(API_KEY_ENV, "").strip()


def _headers() -> dict[str, str]:
    key = _api_key()
    if not key:
        raise InstantlyError("INSTANTLY_API_KEY is not set")
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _request(method: str, path: str, params: dict[str, Any] | None = None, payload: Any = None, timeout: int = 30) -> Any:
    try:
        import requests
    except Exception as exc:  # pragma: no cover
        raise InstantlyError(f"requests library unavailable: {exc}") from exc
    url = BASE_URL + path
    resp = requests.request(method, url, headers=_headers(), params=params, json=payload, timeout=timeout)
    if resp.status_code == 401:
        raise InstantlyError("401 Unauthorized — check INSTANTLY_API_KEY")
    if resp.status_code == 403:
        raise InstantlyError("403 Forbidden — API key lacks required scope/plan feature")
    if resp.status_code == 429:
        raise InstantlyError("429 Rate limited — back off and retry later")
    if resp.status_code >= 400:
        raise InstantlyError(f"{resp.status_code} {resp.reason}: {resp.text[:300]}")
    if resp.status_code == 204 or not resp.content:
        return {}
    return resp.json()


def check_auth() -> tuple[bool, str]:
    """Check API key presence and authentication. Never prints the key."""
    if not _api_key():
        return False, "INSTANTLY_API_KEY is MISSING (integration PENDING — set it in .env)"
    try:
        data = _request("GET", "/api/v2/accounts", params={"limit": 1})
        items = data.get("items", data) if isinstance(data, dict) else data
        return True, f"Authenticated. Accounts endpoint responded ({len(items) if isinstance(items, list) else 'ok'})."
    except InstantlyError as exc:
        return False, str(exc)
    except Exception as exc:
        return False, f"Connection error: {exc}"


def list_campaigns(limit: int = 20) -> Any:
    return _request("GET", "/api/v2/campaigns", params={"limit": limit})


def get_campaign(campaign_id: str) -> Any:
    return _request("GET", f"/api/v2/campaigns/{campaign_id}")


def list_blocklist_entries(limit: int = 100) -> Any:
    return _request("GET", "/api/v2/block-lists-entries", params={"limit": limit})


def _lead_payload(lead: dict[str, Any]) -> dict[str, Any]:
    email = str(lead.get("public_email") or lead.get("email") or "").strip().lower()
    contact_name = str(lead.get("contact_name") or "").strip()
    parts = contact_name.split(" ", 1) if contact_name else ["", ""]
    return {
        "email": email,
        "first_name": parts[0],
        "last_name": parts[1] if len(parts) > 1 else "",
        "company_name": str(lead.get("company_name") or "").strip(),
        "company_domain": str(lead.get("website") or "").strip(),
        "phone": str(lead.get("public_phone") or lead.get("phone") or "").strip(),
        "personalization": str(lead.get("personalization") or "").strip(),
        "custom_variables": {
            "prospect_id": lead.get("prospect_id", ""),
            "icp_score": str(lead.get("icp_score", "")),
            "message_angle": lead.get("message_angle", ""),
        },
    }


def add_leads_to_campaign(campaign_id: str, leads: list[dict[str, Any]]) -> Any:
    """Import leads into an existing campaign. Does NOT activate the campaign.

    Only called by sending_controller.py after a valid signed approval.
    """
    if not campaign_id:
        raise InstantlyError("campaign_id is required")
    payload = {
        "campaign_id": campaign_id,
        "leads": [_lead_payload(lead) for lead in leads],
    }
    return _request("POST", "/api/v2/leads/add", payload=payload)


def main() -> int:
    load_env()
    parser = argparse.ArgumentParser(description="Instantly API v2 client (read/check only)")
    parser.add_argument("--check", action="store_true", help="Check API key and authentication")
    parser.add_argument("--list-campaigns", action="store_true", help="List campaigns")
    parser.add_argument("--campaign-status", help="Get a campaign by ID")
    parser.add_argument("--list-blocklist", action="store_true", help="List blocklist entries")
    args = parser.parse_args()

    if args.check or (not args.list_campaigns and not args.campaign_status and not args.list_blocklist):
        ok, message = check_auth()
        print(f"Instantly API: {'OK' if ok else 'PENDING/FAILED'} — {message}")
        log_action("instantly.check", f"ok={ok}")
        return 0 if ok else 1
    try:
        if args.list_campaigns:
            data = list_campaigns()
            items = data.get("items", data) if isinstance(data, dict) else data
            print(f"Campaigns: {len(items) if isinstance(items, list) else 'n/a'}")
            if isinstance(items, list):
                for c in items:
                    print(f"  - {c.get('id')} | {c.get('name')} | status={c.get('status')}")
        if args.campaign_status:
            print(json.dumps(get_campaign(args.campaign_status), indent=2)[:2000])
        if args.list_blocklist:
            print(json.dumps(list_blocklist_entries(), indent=2)[:2000])
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
