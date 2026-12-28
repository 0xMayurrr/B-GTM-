"""CRM Agent — deduplicated local CRM sync and optional Google Sheets sync."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from common import CRM_DIR, read_csv, write_csv
from sqlalchemy import select
from sqlalchemy.orm import Session

from crm_store import schema_tabs

from ..services import log_activity, utcnow
from .base import BaseAgent


def _tab_path(tab: str) -> Path:
    return Path(os.getenv("ONEBOX_CRM_DIR", "").strip() or str(CRM_DIR)) / f"{tab}.csv"


def _load_tab(tab: str) -> list[dict[str, str]]:
    return read_csv(_tab_path(tab))


def _save_tab(tab: str, rows: list[dict[str, Any]]) -> None:
    cols = schema_tabs().get(tab, list(rows[0].keys()) if rows else [])
    write_csv(_tab_path(tab), rows, fieldnames=cols)


class CrmAgent(BaseAgent):
    name = "crm"

    def run(self, db: Session, campaign: Any) -> dict[str, Any]:
        from .. import models

        leads = db.scalars(select(models.Lead).where(models.Lead.campaign_id == campaign.id)).all()
        rows = _load_tab("Prospects")
        by_domain = {r.get("website", "").lower().rstrip("/"): i for i, r in enumerate(rows) if r.get("website")}
        added = 0
        updated = 0
        now = utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        for lead in leads:
            key = (lead.website or lead.domain).lower().rstrip("/")
            rec = {
                "prospect_id": lead.prospect_id or f"OBXT-{lead.id:05d}",
                "company_name": lead.company_name,
                "country": lead.country,
                "city": lead.city,
                "area": lead.area,
                "industry": lead.industry,
                "segment": lead.segment,
                "website": lead.website,
                "public_email": lead.public_email,
                "email_source_url": lead.email_source_url,
                "phone": lead.phone,
                "whatsapp": lead.whatsapp,
                "linkedin_url": lead.linkedin_url,
                "instagram_url": lead.instagram_url,
                "facebook_url": lead.facebook_url,
                "x_url": lead.x_url,
                "source_urls": ";".join(lead.source_urls or []),
                "research_date": now[:10],
                "verification_status": lead.audit_status or "pending",
                "icp_score": str(lead.icp_score or ""),
                "digital_audit_status": lead.audit_status,
                "opportunity_summary": ";".join((lead.audit_findings or {}).get("findings", {}).get("opportunity_flags", [])),
                "stage": lead.outreach_status,
                "notes": "; ".join(lead.research_notes or [])[:500],
                "created_at": now,
                "updated_at": now,
            }
            if key and key in by_domain:
                idx = by_domain[key]
                rows[idx].update({k: v for k, v in rec.items() if v})
                updated += 1
            else:
                rows.append(rec)
                if key:
                    by_domain[key] = len(rows) - 1
                added += 1
        _save_tab("Prospects", rows)

        supp = _load_tab("Suppression")
        supp_keys = {r.get("email_or_domain", "").lower() for r in supp}
        new_supp = 0
        for s in db.scalars(select(models.Suppression)).all():
            if s.email_or_domain.lower() not in supp_keys:
                supp.append({
                    "email_or_domain": s.email_or_domain,
                    "prospect_id": "",
                    "company_name": "",
                    "reason": s.reason,
                    "source": s.source,
                    "date_added": s.date_added.strftime("%Y-%m-%d"),
                    "added_by": s.added_by,
                    "notes": s.notes,
                })
                new_supp += 1
        _save_tab("Suppression", supp)

        sheets_synced = False
        if os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip() or (
            os.getenv("GOOGLE_OAUTH_CLIENT_FILE", "").strip() and os.getenv("GOOGLE_OAUTH_TOKEN_FILE", "").strip()
        ):
            try:
                from ..integrations import sheets

                sheets.sync(["Prospects", "Suppression"])
                sheets_synced = True
            except Exception as exc:
                self.log(db, campaign.id, f"Google Sheets sync failed: {exc}", "warning")

        self.log(db, campaign.id, f"CRM sync: {added} added, {updated} updated, {new_supp} suppression entries; Sheets={sheets_synced}.")
        return {"added": added, "updated": updated, "suppression_added": new_supp, "sheets_synced": sheets_synced}
