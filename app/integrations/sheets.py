"""Google Sheets CRM integration wrapper."""
from __future__ import annotations

import sheets_crm


def check() -> int:
    return sheets_crm.check()


def sync(tabs: list[str] | None = None) -> int:
    return sheets_crm.sync(tabs)
