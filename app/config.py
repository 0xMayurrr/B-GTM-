"""Runtime configuration for ONEBOX GTM."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from common import load_config, load_env  # noqa: E402

load_env()

POLICY = load_config("campaign-policy.json") or {}
PACKAGES = load_config("packages.json") or {}
ICP = load_config("icp.json") or {}

DEFAULT_PACKAGE = "Growth"
DEFAULT_CAMPAIGN_ID = "mission-001"

DEFAULT_SETTINGS: dict[str, Any] = {
    "mode": "mock",
    "ai_provider": "opencode",
    "ai_model": "opencode/deepseek-v4.1-flash-free",
    "ai_base_url": "",
    "ai_temperature": 0.2,
    "emergency_stop": False,
    "worker_poll_seconds": 2,
    "discovery_max_results": 20,
    "webhook_token_configured": False,
    "sender_identity": "hello@buildicy.com",
    "postal_address": "[POSTAL ADDRESS]",
    "notes": "",
}


def policy_limits() -> dict[str, Any]:
    return POLICY.get("limits", {})


def max_daily_limit() -> int:
    return int(policy_limits().get("daily_sending_limit", 20))


def min_icp_score() -> int:
    return int(policy_limits().get("min_icp_score", 80))


def allowed_packages() -> list[str]:
    return list(PACKAGES.get("packages", {}).keys())


def env_set(name: str) -> bool:
    return bool(os.getenv(name, "").strip())


def data_path(relative: str) -> Path:
    return PROJECT_ROOT / relative
