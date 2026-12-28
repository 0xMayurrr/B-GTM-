"""Shared utilities for the BUILDICY / ONEBOX GTM automation scripts.

Run all scripts from the project root. Paths are resolved relative to this file
so scripts work regardless of the current working directory.
"""
from __future__ import annotations

import csv
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"
PROSPECTS_DIR = DATA_DIR / "prospects"
RESEARCH_DIR = DATA_DIR / "research"
AUDITS_DIR = DATA_DIR / "audits"
CRM_DIR = DATA_DIR / "crm"
CAMPAIGNS_DIR = PROJECT_ROOT / "campaigns"
DRAFTS_DIR = CAMPAIGNS_DIR / "drafts"
APPROVED_DIR = CAMPAIGNS_DIR / "approved"
SENT_DIR = CAMPAIGNS_DIR / "sent"
REPORTS_DIR = PROJECT_ROOT / "reports"
LOGS_DIR = PROJECT_ROOT / "logs"

PACKAGES_PATH = CONFIG_DIR / "packages.json"
ICP_PATH = CONFIG_DIR / "icp.json"
POLICY_PATH = CONFIG_DIR / "campaign-policy.json"
CRM_SCHEMA_PATH = CONFIG_DIR / "crm-schema.json"
APPROVAL_LOCK_PATH = CONFIG_DIR / "approval-lock.json"


def load_env() -> None:
    """Load .env from the project root when python-dotenv is available."""
    try:
        from dotenv import load_dotenv

        load_dotenv(PROJECT_ROOT / ".env")
    except Exception:
        # .env is optional; environment variables still work.
        pass


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def log_action(action: str, details: str = "") -> None:
    """Append an execution log entry to logs/execution.log."""
    ensure_dir(LOGS_DIR)
    line = f"{now_iso()} | {action} | {details}".rstrip(" |")
    with (LOGS_DIR / "execution.log").open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def read_json(path: Path | str, default: Any = None) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    with p.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: Path | str, data: Any) -> None:
    p = Path(path)
    ensure_dir(p.parent)
    with p.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def read_csv(path: Path | str) -> list[dict[str, str]]:
    p = Path(path)
    if not p.exists():
        return []
    with p.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path | str, rows: Iterable[dict[str, Any]], fieldnames: list[str] | None = None) -> None:
    p = Path(path)
    ensure_dir(p.parent)
    rows = list(rows)
    if fieldnames is None:
        fieldnames = list(rows[0].keys()) if rows else []
    with p.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def load_config(name: str) -> Any:
    return read_json(CONFIG_DIR / name, default={})


def normalize_domain(url: str | None) -> str:
    """Return a lowercase bare domain from a URL or domain string."""
    if not url:
        return ""
    value = str(url).strip()
    if not value:
        return ""
    if "://" not in value:
        value = "https://" + value
    try:
        host = urlparse(value).netloc.lower()
    except Exception:
        host = value.lower()
    host = host.split("@")[-1].split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    return host.rstrip(".")


def normalize_name(name: str | None) -> str:
    if not name:
        return ""
    s = re.sub(r"[^a-z0-9]+", " ", str(name).lower())
    return " ".join(s.split())


def normalize_phone(phone: str | None) -> str:
    if not phone:
        return ""
    digits = re.sub(r"\D+", "", str(phone))
    return digits[-9:] if len(digits) >= 9 else digits


def normalize_email(email: str | None) -> str:
    if not email:
        return ""
    return str(email).strip().lower()


def slugify(value: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return s or "unknown"


def masked_status(env_name: str) -> str:
    """Return SET/MISSING without ever printing a secret value."""
    value = os.getenv(env_name, "")
    return "SET" if value.strip() else "MISSING"
