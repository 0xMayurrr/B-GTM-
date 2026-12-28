#!/usr/bin/env python3
"""Google Sheets CRM integration for BUILDICY / ONEBOX INTERNATIONAL CRM.

Uses the official Google Sheets API (google-api-python-client).
Credentials are read from environment variables (never hardcoded):
  - GOOGLE_SERVICE_ACCOUNT_FILE (recommended) OR GOOGLE_OAUTH_TOKEN_FILE (+ client file)
  - GOOGLE_SHEETS_SPREADSHEET_ID (optional for --create)

Workbook name: "BUILDICY – ONEBOX INTERNATIONAL CRM" with 8 tabs:
Prospects, Qualified, Outreach, Replies, Meetings, Clients, Suppression, Reports.

Examples:
    python scripts/sheets_crm.py --check
    python scripts/sheets_crm.py --create
    python scripts/sheets_crm.py --sync
    python scripts/sheets_crm.py --sync --tabs Prospects,Qualified
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (  # noqa: E402
    CRM_DIR,
    PROJECT_ROOT,
    load_config,
    load_env,
    log_action,
    read_csv,
    read_json,
)

SCOPES = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.file"]
WORKBOOK_NAME = "BUILDICY – ONEBOX INTERNATIONAL CRM"


def schema_tabs() -> dict[str, list[str]]:
    schema = load_config("crm-schema.json")
    return {tab: info["columns"] for tab, info in schema.get("tabs", {}).items()}


def get_credentials():
    """Return google credentials or (None, reason)."""
    load_env()
    try:
        from google.oauth2 import service_account
        from google.oauth2.credentials import Credentials as UserCredentials
        from google.auth.transport.requests import Request
    except Exception as exc:
        return None, f"google auth libraries missing: {exc}"

    sa_file = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
    if sa_file:
        if not Path(sa_file).exists():
            return None, f"GOOGLE_SERVICE_ACCOUNT_FILE set but file not found: {sa_file}"
        try:
            creds = service_account.Credentials.from_service_account_file(sa_file, scopes=SCOPES)
            return creds, "service_account"
        except Exception as exc:
            return None, f"service account auth failed: {exc}"

    token_file = os.getenv("GOOGLE_OAUTH_TOKEN_FILE", "").strip()
    if token_file:
        if not Path(token_file).exists():
            return None, f"GOOGLE_OAUTH_TOKEN_FILE set but file not found: {token_file}"
        try:
            creds = UserCredentials.from_authorized_user_file(token_file, SCOPES)
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            return creds, "oauth_token"
        except Exception as exc:
            return None, f"oauth token auth failed: {exc}"

    return None, "No Google credentials configured (set GOOGLE_SERVICE_ACCOUNT_FILE or GOOGLE_OAUTH_TOKEN_FILE in .env)"


def sheets_service(creds):
    from googleapiclient.discovery import build

    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def check() -> int:
    creds, reason = get_credentials()
    print(f"Google credentials: {'OK' if creds else 'PENDING'} ({reason})")
    if not creds:
        print("To enable Google Sheets CRM:")
        print("  1. Create a Google Cloud project and enable Google Sheets API + Google Drive API.")
        print("  2. Create a service account, download the JSON key to a secure path outside git.")
        print("  3. Set GOOGLE_SERVICE_ACCOUNT_FILE=<path> in .env.")
        print("  4. Share the target spreadsheet with the service account email (Editor).")
        print("  5. Set GOOGLE_SHEETS_SPREADSHEET_ID in .env, or run --create.")
        print("Local CSV CRM remains fully usable in data/crm/.")
        return 0
    sid = os.getenv("GOOGLE_SHEETS_SPREADSHEET_ID", "").strip()
    if not sid:
        print("Spreadsheet ID: not set. Run --create (or set GOOGLE_SHEETS_SPREADSHEET_ID).")
        return 0
    try:
        svc = sheets_service(creds)
        meta = svc.spreadsheets().get(spreadsheetId=sid, fields="properties.title,sheets.properties.title").execute()
        print(f"Connected to spreadsheet: {meta.get('properties', {}).get('title')!r}")
        print("Tabs: " + ", ".join(s.get("properties", {}).get("title", "") for s in meta.get("sheets", [])))
    except Exception as exc:
        print(f"Sheets API check failed: {exc}")
        return 1
    return 0


def create_spreadsheet() -> int:
    creds, reason = get_credentials()
    if not creds:
        print(f"PENDING: cannot create spreadsheet — {reason}")
        return 2
    svc = sheets_service(creds)
    tabs = schema_tabs()
    body = {
        "properties": {"title": WORKBOOK_NAME},
        "sheets": [{"properties": {"title": tab}} for tab in tabs],
    }
    try:
        created = svc.spreadsheets().create(body=body, fields="spreadsheetId,properties.title,sheets.properties.title").execute()
    except Exception as exc:
        print(f"Create failed: {exc}")
        return 1
    sid = created["spreadsheetId"]
    print(f"Created spreadsheet: {created.get('properties', {}).get('title')} (id={sid})")
    # write header rows
    for tab, cols in tabs.items():
        svc.spreadsheets().values().update(
            spreadsheetId=sid, range=f"'{tab}'!A1", valueInputOption="RAW", body={"values": [cols]}
        ).execute()
    print("Headers written to all tabs.")
    print(f"Add to .env: GOOGLE_SHEETS_SPREADSHEET_ID={sid}")
    print("Then share the spreadsheet with the service account email as Editor if not already.")
    log_action("sheets_crm.create", f"spreadsheet_id={sid} tabs={len(tabs)}")
    return 0


def ensure_tabs(svc, sid: str, wanted: list[str]) -> None:
    meta = svc.spreadsheets().get(spreadsheetId=sid, fields="sheets.properties.title").execute()
    existing = {s["properties"]["title"] for s in meta.get("sheets", [])}
    missing = [t for t in wanted if t not in existing]
    if not missing:
        return
    requests = [{"addSheet": {"properties": {"title": t}}} for t in missing]
    svc.spreadsheets().batchUpdate(spreadsheetId=sid, body={"requests": requests}).execute()
    print("Added missing tabs: " + ", ".join(missing))


def sync(tabs_wanted: list[str] | None = None) -> int:
    creds, reason = get_credentials()
    if not creds:
        print(f"PENDING: cannot sync — {reason}")
        return 2
    sid = os.getenv("GOOGLE_SHEETS_SPREADSHEET_ID", "").strip()
    if not sid:
        print("PENDING: GOOGLE_SHEETS_SPREADSHEET_ID not set. Run --create or set the ID in .env.")
        return 2
    svc = sheets_service(creds)
    all_tabs = schema_tabs()
    tabs = tabs_wanted or list(all_tabs.keys())
    invalid = [t for t in tabs if t not in all_tabs]
    if invalid:
        print(f"Unknown tabs: {invalid}. Valid: {list(all_tabs)}")
        return 2
    try:
        ensure_tabs(svc, sid, tabs)
    except Exception as exc:
        print(f"Could not read/create tabs: {exc}")
        return 1
    for tab in tabs:
        cols = all_tabs[tab]
        rows = read_csv(CRM_DIR / f"{tab}.csv") if (CRM_DIR / f"{tab}.csv").exists() else []
        values = [cols] + [[str(r.get(c, "") or "") for c in cols] for r in rows]
        try:
            svc.spreadsheets().values().clear(spreadsheetId=sid, range=f"'{tab}'!A:ZZ").execute()
            svc.spreadsheets().values().update(
                spreadsheetId=sid, range=f"'{tab}'!A1", valueInputOption="RAW", body={"values": values}
            ).execute()
            print(f"Synced {tab}: {len(rows)} rows")
            log_action("sheets_crm.sync", f"tab={tab} rows={len(rows)}")
        except Exception as exc:
            print(f"Failed syncing {tab}: {exc}")
            return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Google Sheets CRM (BUILDICY – ONEBOX INTERNATIONAL CRM)")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--create", action="store_true")
    parser.add_argument("--sync", action="store_true")
    parser.add_argument("--tabs", default="", help="Comma-separated tab names for --sync")
    args = parser.parse_args()
    if args.check:
        return check()
    if args.create:
        return create_spreadsheet()
    if args.sync:
        wanted = [t.strip() for t in args.tabs.split(",") if t.strip()] or None
        return sync(wanted)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
