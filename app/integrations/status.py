"""Connection status reporting without exposing secrets."""
from __future__ import annotations

import os
from typing import Any

from ..config import env_set

INTEGRATIONS = {
    "opencode": {
        "label": "OpenCode Free Model Pool",
        "env": [],
        "purpose": "Primary free AI provider (9 verified opencode/* models, no paid API required)",
    },
    "openstreetmap": {
        "label": "OpenStreetMap / Overpass API",
        "env": [],
        "purpose": "Free business discovery fallback (no API key or billing card required)",
    },
    "duckduckgo": {
        "label": "DuckDuckGo Web Search",
        "env": [],
        "purpose": "Free web search discovery fallback (no API key required)",
    },
    "serper": {
        "label": "Serper.dev (Google Search + Maps)",
        "env": ["SERPER_API_KEY"],
        "purpose": "Real Google Maps + Google Search discovery, website resolution & public LinkedIn index",
    },
    "apollo": {
        "label": "Apollo.io Enrichment",
        "env": ["APOLLO_API_KEY"],
        "purpose": "Decision-maker and business email discovery/enrichment",
    },
    "lusha": {
        "label": "Lusha Enrichment",
        "env": ["LUSHA_API_KEY"],
        "purpose": "Additional company/contact enrichment fallback",
    },
    "snov": {
        "label": "Snov.io Enrichment",
        "env": ["SNOV_CLIENT_ID", "SNOV_CLIENT_SECRET"],
        "purpose": "Additional domain email discovery fallback",
    },
    "google_maps": {
        "label": "Google Maps / Places API",
        "env": ["GOOGLE_MAPS_API_KEY"],
        "purpose": "Compliant business discovery (Places API New, Text Search)",
    },
    "google_sheets": {
        "label": "Google Sheets CRM",
        "env": ["GOOGLE_SERVICE_ACCOUNT_FILE", "GOOGLE_OAUTH_CLIENT_FILE", "GOOGLE_OAUTH_TOKEN_FILE"],
        "purpose": "CRM sync to the ONEBOX International CRM workbook",
    },
    "instantly": {
        "label": "Instantly API v2",
        "env": ["INSTANTLY_API_KEY"],
        "purpose": "Authorised lead import to an approved campaign (human activates sending)",
    },
    "smtp": {
        "label": "Direct SMTP (Free Sender)",
        "env": ["SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM"],
        "purpose": "Free plain-text sending via your own mailbox (Gmail App Password / Zoho / domain SMTP) after approval",
    },
    "approval_signing": {
        "label": "Campaign Approval Signing",
        "env": ["APPROVAL_SIGNING_KEY"],
        "purpose": "HMAC-SHA256 verification of human-signed campaign approvals",
    },
    "email_verification": {
        "label": "Email Verification Provider",
        "env": ["HUNTER_API_KEY"],
        "purpose": "Pre-send email verification (required for live outreach)",
    },
    "ai_provider": {
        "label": "AI Model Provider",
        "env": ["OPENAI_API_KEY", "GOOGLE_API_KEY"],
        "purpose": "Market research and outreach personalisation",
    },
    "webhook": {
        "label": "Instantly Webhook",
        "env": ["ONEBOX_WEBHOOK_TOKEN"],
        "purpose": "Authenticated reply/bounce/opt-out event ingestion",
    },
}


def status_map() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for key, meta in INTEGRATIONS.items():
        present = [e for e in meta["env"] if env_set(e)]
        if key == "opencode":
            from . import opencode

            ready = bool(opencode.check_status().get("connected"))
        elif key in ("openstreetmap", "duckduckgo"):
            ready = True
        elif key == "serper":
            from . import serper

            ready = serper.is_configured()
        elif key == "apollo":
            from . import enrichment

            ready = enrichment.apollo_configured()
        elif key == "lusha":
            from . import enrichment

            ready = enrichment.lusha_configured()
        elif key == "snov":
            from . import enrichment

            ready = enrichment.snov_configured()
        elif key == "smtp":
            from . import smtp

            ready = smtp.is_configured()
        elif key == "google_sheets":
            ready = bool(os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()) or (
                env_set("GOOGLE_OAUTH_CLIENT_FILE") and env_set("GOOGLE_OAUTH_TOKEN_FILE")
            )
        else:
            ready = bool(present)
        out[key] = {
            "label": meta["label"],
            "purpose": meta["purpose"],
            "status": "CONNECTED" if ready else "PENDING",
            "configured_env": present,
            "required_env": meta["env"],
            "missing_env": [e for e in meta["env"] if not env_set(e)],
        }
    return out


def required_credentials() -> list[str]:
    out: list[str] = []
    for meta in INTEGRATIONS.values():
        for env in meta["env"]:
            if not env_set(env):
                out.append(env)
    return sorted(set(out))
