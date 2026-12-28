"""Job orchestration and dispatch for the persistent worker."""
from __future__ import annotations

import os
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from approval_controller import verify_lock

from .agents.campaign_tracking import CampaignTrackingAgent
from .agents.crm import CrmAgent
from .agents.lead_discovery import LeadDiscoveryAgent
from .agents.market_research import MarketResearchAgent
from .agents.outreach_personalisation import OutreachPersonalisationAgent
from .agents.qualification import QualificationAgent
from .agents.website_audit import WebsiteAuditAgent
from .config import POLICY, env_set
from .integrations import instantly as instantly_api
from .integrations import smtp as smtp_api
from .services import (
    auto_stop_check,
    enqueue_job,
    evaluate_send_gate,
    is_emergency_stop,
    log_activity,
    runtime_settings,
    utcnow,
    validate_campaign_approval,
)


def live_readiness(db: Session, campaign: Any) -> list[str]:
    errors = list(verify_lock())
    has_instantly = env_set("INSTANTLY_API_KEY")
    has_smtp = smtp_api.is_configured()
    if not has_instantly and not has_smtp:
        errors.append("Configure INSTANTLY_API_KEY or free SMTP env vars (SMTP_HOST, SMTP_USERNAME, SMTP_PASSWORD, SMTP_FROM)")
    if not env_set("APPROVAL_SIGNING_KEY"):
        errors.append("APPROVAL_SIGNING_KEY is not configured")
    approval = validate_campaign_approval(db, campaign.id)
    if not approval.get("valid"):
        errors.extend(approval.get("errors") or ["no valid signed approval"])
    if has_instantly and not approval.get("approved_instantly_campaign_id") and not campaign.approved_instantly_campaign_id:
        errors.append("approval record must include approved_instantly_campaign_id")
    if not campaign.approved_templates:
        errors.append("campaign has no approved email templates")
    if not campaign.consent_basis:
        errors.append("human must confirm a lawful basis for contact before live sending")
    if has_instantly:
        ok, auth_msg = instantly_api.check_auth()
        if not ok:
            errors.append(f"Instantly auth failed: {auth_msg}")
    elif has_smtp:
        ok, auth_msg = smtp_api.check_auth()
        if not ok:
            errors.append(f"SMTP auth failed: {auth_msg}")
    return errors


def start_campaign(db: Session, campaign: Any) -> dict[str, Any]:
    from . import models

    if is_emergency_stop(db):
        return {"ok": False, "errors": ["Global emergency STOP is active"]}
    settings = runtime_settings(db)
    mode = settings.get("mode", "mock")
    campaign.mode = mode
    if mode == "live":
        errors = live_readiness(db, campaign)
        if errors:
            campaign.last_error = "; ".join(errors)[:800]
            db.commit()
            log_activity(db, campaign.id, "warning", "Live start BLOCKED: " + campaign.last_error)
            return {"ok": False, "errors": errors}
    campaign.status = "running"
    campaign.started_at = utcnow()
    campaign.paused_at = None
    campaign.stopped_at = None
    campaign.last_error = ""
    db.commit()
    enqueue_job(db, campaign.id, "market_research", f"research:{campaign.id}:v1")
    enqueue_job(db, campaign.id, "discover", f"discover:{campaign.id}:v1")
    enqueue_job(db, campaign.id, "sync_crm", f"sync_crm:{campaign.id}:post_discover", run_after=utcnow() + timedelta(seconds=30))
    log_activity(db, campaign.id, "info", f"Campaign started in {mode.upper()} mode (no live sends unless approved and live mode).")
    return {"ok": True, "errors": [], "mode": mode}


def pause_campaign(db: Session, campaign: Any) -> None:
    from . import models

    campaign.status = "paused"
    campaign.paused_at = utcnow()
    db.commit()
    log_activity(db, campaign.id, "info", "Campaign paused.")


def stop_campaign(db: Session, campaign: Any, reason: str = "stopped by human") -> None:
    from . import models

    campaign.status = "stopped"
    campaign.stopped_at = utcnow()
    campaign.last_error = reason
    for job in db.scalars(select(models.Job).where(models.Job.campaign_id == campaign.id, models.Job.status == "pending")).all():
        job.status = "skipped"
        job.error = reason
    db.commit()
    log_activity(db, campaign.id, "info", f"Campaign stopped: {reason}")


def send_step(db: Session, job: Any, lead: Any, campaign: Any, step: int) -> dict[str, Any]:
    from . import models

    draft_key = f"draft:{campaign.id}:{lead.id}:{step}"
    draft = db.scalar(select(models.EmailEvent).where(models.EmailEvent.idempotency_key == draft_key))
    if not draft:
        return {"status": "skipped", "reason": "no_draft"}
    approval = validate_campaign_approval(db, campaign.id) if campaign.mode == "live" else None
    allowed, reasons = evaluate_send_gate(db, campaign, lead, step, approval=approval)
    if not allowed:
        log_activity(db, campaign.id, "warning", f"Send gate blocked {lead.company_name} step {step}: {', '.join(reasons[:5])}")
        return {"status": "blocked", "reasons": reasons}

    idem = f"send:{campaign.id}:{lead.id}:{step}"
    if db.scalar(select(models.EmailEvent.id).where(models.EmailEvent.idempotency_key == idem)):
        return {"status": "already_processed"}

    if campaign.mode == "mock":
        db.add(models.EmailEvent(
            campaign_id=campaign.id,
            lead_id=lead.id,
            event_type="sent",
            step=step,
            subject=draft.subject,
            body_preview=draft.body_preview,
            idempotency_key=idem,
            payload={"mock": True, "note": "Mock queued send — no email was transmitted"},
        ))
        lead.outreach_status = "mock_sent"
        lead.last_contact_at = utcnow()
        db.commit()
        CampaignTrackingAgent().process_event(
            db,
            campaign.id,
            "sent",
            {"step": step, "email": lead.public_email, "mock": True},
            f"mock-sent:{campaign.id}:{lead.id}:{step}",
            create_event=False,
        )
        log_activity(db, campaign.id, "info", f"MOCK send recorded for {lead.company_name} step {step} (no real email sent).")
        enqueue_job(db, campaign.id, "sync_crm", f"sync_crm:{campaign.id}:post_send_{lead.id}_{step}")
        return {"status": "mock_sent"}

    approved_campaign_id = (approval or {}).get("approved_instantly_campaign_id") or campaign.approved_instantly_campaign_id
    payload = draft.payload or {}
    if not env_set("INSTANTLY_API_KEY") and smtp_api.is_configured():
        try:
            smtp_res = smtp_api.send_email(
                to_email=lead.public_email,
                subject=draft.subject,
                body_text=str(payload.get("body") or draft.body_preview or ""),
            )
        except Exception as exc:
            db.add(models.EmailEvent(
                campaign_id=campaign.id,
                lead_id=lead.id,
                event_type="auth_failure" if "auth" in str(exc).lower() else "send_error",
                idempotency_key=idem + ":err",
                payload={"error": str(exc)[:400], "transport": "smtp"},
            ))
            db.commit()
            raise
        db.add(models.EmailEvent(
            campaign_id=campaign.id,
            lead_id=lead.id,
            event_type="sent",
            step=step,
            subject=draft.subject,
            body_preview=draft.body_preview,
            idempotency_key=idem,
            payload={"transport": "smtp", "from": smtp_res.get("from", ""), "mock": False},
        ))
        lead.outreach_status = "sent"
        lead.last_contact_at = utcnow()
        db.commit()
        CampaignTrackingAgent().process_event(
            db,
            campaign.id,
            "sent",
            {"step": step, "email": lead.public_email, "transport": "smtp"},
            f"smtp-sent:{campaign.id}:{lead.id}:{step}",
            create_event=False,
        )
        log_activity(db, campaign.id, "info", f"SMTP sent to {lead.company_name} step {step}.")
        enqueue_job(db, campaign.id, "sync_crm", f"sync_crm:{campaign.id}:post_send_{lead.id}_{step}")
        return {"status": "sent"}

    lead_data = {
        "email": lead.public_email,
        "company_name": lead.company_name,
        "website": lead.website,
        "phone": lead.phone,
        "prospect_id": lead.prospect_id,
        "icp_score": lead.icp_score,
        "personalization": (payload.get("body") or "")[:900],
        "message_angle": "digital_presence_gap",
    }
    try:
        result = instantly_api.import_leads(approved_campaign_id, [lead_data])
    except Exception as exc:
        db.add(models.EmailEvent(
            campaign_id=campaign.id,
            lead_id=lead.id,
            event_type="auth_failure" if "401" in str(exc) or "403" in str(exc) else "import_error",
            idempotency_key=idem + ":err",
            payload={"error": str(exc)[:400]},
        ))
        db.commit()
        raise
    db.add(models.EmailEvent(
        campaign_id=campaign.id,
        lead_id=lead.id,
        event_type="imported_to_instantly",
        step=step,
        subject=draft.subject,
        body_preview=draft.body_preview,
        idempotency_key=idem,
        payload={"instantly_campaign_id": approved_campaign_id, "response": str(result)[:400], "mock": False},
    ))
    lead.outreach_status = "queued_in_instantly"
    lead.last_contact_at = utcnow()
    db.commit()
    log_activity(db, campaign.id, "info", f"Imported {lead.company_name} into approved Instantly campaign {approved_campaign_id} (human activates sending).")
    return {"status": "imported"}


def dispatch_job(db: Session, job: Any, worker_id: str) -> str:
    from . import models

    campaign = db.get(models.Campaign, job.campaign_id)
    if campaign is None:
        return "missing_campaign"
    lead = db.get(models.Lead, job.lead_id) if job.lead_id else None
    jt = job.job_type

    if jt == "market_research":
        MarketResearchAgent().run(db, campaign)
    elif jt == "discover":
        LeadDiscoveryAgent().run(db, campaign)
    elif jt == "audit":
        if lead:
            WebsiteAuditAgent().run(db, lead)
    elif jt == "qualify":
        pending = db.scalar(
            select(models.Job.id).where(
                models.Job.campaign_id == campaign.id,
                models.Job.job_type == "audit",
                models.Job.status.in_(("pending", "running")),
            )
        )
        if pending:
            job.status = "pending"
            job.run_after = utcnow() + timedelta(seconds=2)
            db.commit()
            return "deferred_until_audits_done"
        QualificationAgent().run(db, campaign)
    elif jt in ("personalise", "followup"):
        if lead:
            step = int((job.payload or {}).get("step", 1))
            if lead.audit_status != "ok":
                return "skipped_no_live_audit"
            OutreachPersonalisationAgent().run(db, lead, step=step)
    elif jt == "send":
        if lead:
            step = int((job.payload or {}).get("step", 1))
            return send_step(db, job, lead, campaign, step)["status"]
    elif jt == "sync_crm":
        CrmAgent().run(db, campaign)
    elif jt == "track_replies":
        ok, reason = auto_stop_check(db, campaign.id)
        return "ok" if ok else f"auto_stop:{reason}"
    else:
        return "unknown_job_type"
    return "ok"


def run_next_job(db: Session, worker_id: str) -> bool:
    from . import models

    if is_emergency_stop(db):
        return False
    now = utcnow()
    job = db.scalar(
        select(models.Job)
        .where(models.Job.status == "pending", models.Job.run_after <= now)
        .order_by(models.Job.run_after, models.Job.id)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        return False
    job.status = "running"
    job.attempts += 1
    job.locked_at = now
    job.locked_by = worker_id
    db.commit()
    try:
        outcome = dispatch_job(db, job, worker_id)
        if isinstance(outcome, dict) and outcome.get("status") == "blocked":
            reasons = outcome.get("reasons") or []
            permanent = {"suppressed", "stop_on_reply", "lead_blocked", "icp_below_min", "already_sent_step", "emergency_stop_active"}
            if any(r in permanent or r.startswith("auto_stop_threshold") for r in reasons) or job.attempts >= job.max_attempts:
                job.status = "skipped"
            else:
                job.status = "pending"
                job.run_after = utcnow() + timedelta(minutes=1)
            job.error = "blocked: " + ", ".join(reasons[:6])[:500]
        else:
            job.status = "done"
            job.error = "" if outcome in ("ok", "mock_sent", "imported", "already_processed") else str(outcome)[:500]
        db.commit()
    except Exception as exc:
        db.rollback()
        job = db.get(models.Job, job.id)
        job.error = str(exc)[:800]
        if job.attempts < job.max_attempts:
            job.status = "pending"
            job.run_after = utcnow() + timedelta(seconds=5 * job.attempts)
        else:
            job.status = "failed"
        db.commit()
        log_activity(db, job.campaign_id, "error", f"Job {job.job_type} failed: {str(exc)[:240]}")
    return True
