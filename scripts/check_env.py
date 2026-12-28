#!/usr/bin/env python3
"""Show integration and credential status without printing secrets.

Usage:
    python scripts/check_env.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (  # noqa: E402
    APPROVAL_LOCK_PATH,
    CONFIG_DIR,
    CRM_DIR,
    ICP_PATH,
    LOGS_DIR,
    PACKAGES_PATH,
    POLICY_PATH,
    PROJECT_ROOT,
    load_env,
    masked_status,
    read_json,
)


def status_line(label: str, value: str) -> str:
    ok = value not in ("", "MISSING", "unknown", "None") and not str(value).startswith(("error", "SET but", "PENDING"))
    return f"  {'[OK]     ' if ok else '[PENDING]'} {label}: {value}"


def main() -> int:
    load_env()
    print("BUILDICY - ONEBOX GTM environment check")
    print("=" * 44)

    print("\nPython: " + sys.version.split()[0])

    print("\nCredentials (values are never printed):")
    for env_name in [
        "GOOGLE_MAPS_API_KEY",
        "GOOGLE_SERVICE_ACCOUNT_FILE",
        "GOOGLE_OAUTH_CLIENT_FILE",
        "GOOGLE_OAUTH_TOKEN_FILE",
        "GOOGLE_SHEETS_SPREADSHEET_ID",
        "INSTANTLY_API_KEY",
        "APPROVAL_SIGNING_KEY",
        "HUNTER_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENCODE_API_KEY",
    ]:
        if env_name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENCODE_API_KEY"):
            continue  # model provider handled by OpenCode, not these scripts
        print(status_line(env_name, masked_status(env_name)))

    # File-based credentials: verify the path exists if set.
    for env_name in ("GOOGLE_SERVICE_ACCOUNT_FILE", "GOOGLE_OAUTH_CLIENT_FILE", "GOOGLE_OAUTH_TOKEN_FILE"):
        value = os.getenv(env_name, "").strip()
        if value:
            exists = os.path.exists(value)
            print(status_line(f"{env_name} path exists", "ok" if exists else "SET but file missing"))

    print("\nProject files:")
    required_files = {
        "AGENTS.md": PROJECT_ROOT / "AGENTS.md",
        "opencode.jsonc": PROJECT_ROOT / "opencode.jsonc",
        "config/packages.json": PACKAGES_PATH,
        "config/icp.json": ICP_PATH,
        "config/campaign-policy.json": POLICY_PATH,
        "config/crm-schema.json": CONFIG_DIR / "crm-schema.json",
        "config/approval-lock.json": APPROVAL_LOCK_PATH,
        ".env.example": PROJECT_ROOT / ".env.example",
    }
    for label, path in required_files.items():
        print(status_line(label, "present" if path.exists() else "MISSING"))

    print("\nDirectories:")
    for label, path in {
        "data/prospects": PROJECT_ROOT / "data" / "prospects",
        "data/research": PROJECT_ROOT / "data" / "research",
        "data/audits": PROJECT_ROOT / "data" / "audits",
        "data/crm": CRM_DIR,
        "campaigns/drafts": PROJECT_ROOT / "campaigns" / "drafts",
        "campaigns/approved": PROJECT_ROOT / "campaigns" / "approved",
        "campaigns/sent": PROJECT_ROOT / "campaigns" / "sent",
        "reports": PROJECT_ROOT / "reports",
        "logs": LOGS_DIR,
        ".opencode/agents": PROJECT_ROOT / ".opencode" / "agents",
    }.items():
        print(status_line(label, "present" if path.exists() else "MISSING"))

    agents = sorted((PROJECT_ROOT / ".opencode" / "agents").glob("*.md")) if (PROJECT_ROOT / ".opencode" / "agents").exists() else []
    print(f"\nAgents found ({len(agents)}): " + ", ".join(a.stem for a in agents) if agents else "\nAgents found: none")

    skills_dir = PROJECT_ROOT / ".claude" / "skills"
    skills = sorted(p.name for p in skills_dir.iterdir() if p.is_dir() and (p / "SKILL.md").exists()) if skills_dir.exists() else []
    print(f"Skills found ({len(skills)}): " + ", ".join(skills) if skills else "Skills found: none")

    crm_tabs = sorted(p.name for p in CRM_DIR.glob("*.csv")) if CRM_DIR.exists() else []
    print(f"Local CRM tabs ({len(crm_tabs)}): " + ", ".join(crm_tabs) if crm_tabs else "Local CRM tabs: none (run python scripts/crm_store.py init)")

    print("\nCLI tools:")
    for tool in ("opencode", "node", "python", "git", "npx"):
        print(status_line(tool, shutil.which(tool) or "MISSING"))

    try:
        out = subprocess.run(["opencode", "--version"], capture_output=True, text=True, timeout=20, shell=(os.name == "nt"))
        version = (out.stdout or out.stderr).strip().splitlines()[-1] if (out.stdout or out.stderr).strip() else "unknown"
        print(status_line("opencode version", version))
    except Exception as exc:  # pragma: no cover - environment dependent
        print(status_line("opencode version", f"error: {exc}"))

    print("\nPython packages:")
    for pkg in ("requests", "lxml", "pandas", "openpyxl", "googleapiclient", "google.auth", "dotenv"):
        try:
            __import__(pkg)
            print(status_line(pkg, "ok"))
        except Exception:
            print(status_line(pkg, "MISSING"))

    print("\nSummary:")
    maps = masked_status("GOOGLE_MAPS_API_KEY")
    instantly = masked_status("INSTANTLY_API_KEY")
    approval = masked_status("APPROVAL_SIGNING_KEY")
    sheets_ready = masked_status("GOOGLE_SERVICE_ACCOUNT_FILE") == "SET" or masked_status("GOOGLE_OAUTH_TOKEN_FILE") == "SET"
    print(f"  Google Places discovery: {maps}")
    print(f"  Google Sheets CRM:       {'pending credentials' if not sheets_ready else sheets_ready} (spreadsheet id: {masked_status('GOOGLE_SHEETS_SPREADSHEET_ID')})")
    print(f"  Instantly outreach:      {instantly}")
    print(f"  Approval signing key:    {approval}")
    print("  Local CSV CRM:           AVAILABLE")
    print("  Web research tools:      AVAILABLE (OpenCode websearch/webfetch)")

    lock = read_json(APPROVAL_LOCK_PATH, default=None)
    if lock:
        print(f"\nApproval lock file present (version {lock.get('version', '?')}, {len(lock.get('files', {}))} protected files).")
    else:
        print("\nApproval lock file not yet generated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
