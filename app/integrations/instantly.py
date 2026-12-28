"""Instantly API v2 integration wrapper (shortcuts to audited client)."""
from __future__ import annotations

from typing import Any

import instantly_client


def check_auth() -> tuple[bool, str]:
    return instantly_client.check_auth()


def list_campaigns(limit: int = 20) -> Any:
    return instantly_client.list_campaigns(limit=limit)


def get_campaign(campaign_id: str) -> Any:
    return instantly_client.get_campaign(campaign_id)


def list_blocklist(limit: int = 100) -> Any:
    return instantly_client.list_blocklist_entries(limit=limit)


def import_leads(campaign_id: str, leads: list[dict[str, Any]]) -> Any:
    """Import into an existing approved campaign. Never activates sending."""
    return instantly_client.add_leads_to_campaign(campaign_id, leads)
