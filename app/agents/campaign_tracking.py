"""Campaign Tracking Agent — event ingestion, suppression, follow-up scheduling."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from common import normalize_email

from ..config import POLICY
from ..services import auto_stop_check, enqueue_job, log_activity, utcnow
from .base import BaseAgent

POSITIVE_WORDS = ("yes", "interested", "please", "book", "call", "meeting", "tell me", "sounds good")


class CampaignTrackingAgent(BaseAgent):
    name = "campaign-tracking"

    def _find_lead(self, db: Session, campaign_id: str, payload: dict[str, Any]) -> Any | None:
        from .. import models

        email = normalize_email(
            payload.get("email") or payload.get("lead_email") or (payload.get("lead") or {}).get("email") or ""
        )
        if email:
            lead = db.scalar(select(models.Lead).where(models.Lead.public_email == email))
            if lead:
                return lead
        lead_id = payload.get("lead_id") or (payload.get("lead") or {}).get("id")
        if lead_id:
            try:
                return db.get(models.Lead, int(lead_id))
            except Exception:
                pass
        return None

    def process_event(self, db: Session, campaign_id: str, event_type: str, payload: dict[str, Any], event_key: str, create_event: bool = True) -> dict[str, Any]:
        from .. import models

        existing = db.scalar(select(models.WebhookEvent.id).where(models.WebhookEvent.event_key == event_key))
        if existing:
            return {"processed": False, "reason": "duplicate_event"}
        db.add(models.WebhookEvent(
            event_key=event_key,
            provider="instantly",
            event_type=event_type,
            payload=payload,
            processed=True,
        ))
        db.flush()

        lead = self._find_lead(db, campaign_id, payload)
        lead_id = lead.id if lead else None
        if create_event:
            idem = f"webhook:{event_key}"
            db.add(models.EmailEvent(
                campaign_id=campaign_id,
                lead_id=lead_id,
                event_type=event_type,
                idempotency_key=idem,
                payload=payload,
            ))
        limits = POLICY.get("limits", {})
        now = utcnow()

        if lead is not None:
            if event_type == "replied":
                text = str(payload.get("body") or payload.get("text") or payload.get("message") or "").lower()
                lead.reply_status = "positive" if any(w in text for w in POSITIVE_WORDS) else "replied"
                lead.reply_at = now
                lead.outreach_status = "replied"
                for job in db.scalars(select(models.Job).where(models.Job.lead_id == lead.id, models.Job.status == "pending")).all():
                    job.status = "skipped"
                    job.error = "stop_on_reply"
            elif event_type == "opt_out":
                lead.reply_status = "opted_out"
                lead.outreach_status = "opted_out"
                db.add(models.Suppression(
                    email_or_domain=normalize_email(lead.public_email) or lead.domain,
                    lead_id=lead.id,
                    reason="opt_out",
                    source="instantly_webhook",
                    notes=event_key,
                ))
                for job in db.scalars(select(models.Job).where(models.Job.lead_id == lead.id, models.Job.status == "pending")).all():
                    job.status = "skipped"
                    job.error = "opt_out"
            elif event_type == "bounced":
                lead.outreach_status = "bounced"
                lead.email_verification_status = "invalid"
            elif event_type == "complaint":
                lead.outreach_status = "complained"
                db.add(models.Suppression(
                    email_or_domain=normalize_email(lead.public_email) or lead.domain,
                    lead_id=lead.id,
                    reason="complaint",
                    source="instantly_webhook",
                    notes=event_key,
                ))
            elif event_type == "meeting_booked":
                lead.reply_status = "meeting_booked"
                lead.outreach_status = "meeting_booked"
            elif event_type == "sent":
                lead.last_contact_at = now
                lead.outreach_status = "sent"
                step = int(payload.get("step") or 1)
                days = [int(d) for d in (limits.get("follow_up_days") or [4, 9])]
                max_emails = int(limits.get("max_emails_per_prospect", 3))
                if step < max_emails and step - 1 < len(days):
                    next_step = step + 1
                    run_at = now + timedelta(days=days[step - 1])
                    enqueue_job(
                        db,
                        campaign_id,
                        "followup",
                        f"followup:{campaign_id}:{lead.id}:{next_step}",
                        lead_id=lead.id,
                        payload={"step": next_step},
                        run_after=run_at,
                    )
        db.commit()
        ok, reason = auto_stop_check(db, campaign_id)
        log_activity(db, campaign_id, "info" if ok else "warning", f"Tracked {event_type} ({event_key[:60]}); auto_stop_ok={ok}")
        return {"processed": True, "lead_id": lead_id, "auto_stop_ok": ok, "auto_stop_reason": reason}
