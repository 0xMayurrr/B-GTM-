"""Core ONEBOX GTM services: state, metrics, safety gates, approvals, jobs."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from approval_controller import validate_approval
from common import APPROVED_DIR, normalize_domain, normalize_email, log_action
from crm_store import check_suppressed as csv_check_suppressed

from .config import (
    DEFAULT_CAMPAIGN_ID,
    DEFAULT_PACKAGE,
    DEFAULT_SETTINGS,
    PACKAGES,
    POLICY,
    max_daily_limit,
    min_icp_score,
)

VERIFIED_VALUES = {"valid", "verified", "deliverable", "safe", "ok"}
ELIGIBLE_VALUES = {"eligible", "approved", "cleared", "ok"}
POSITIVE_REPLIES = {"positive", "interested", "meeting_requested", "meeting_booked"}
ACTIVE_STATUSES = {"running", "paused", "queued"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if value else ""


def log_activity(db: Session, campaign_id: str, level: str, message: str, details: dict | None = None) -> None:
    from .models import ActivityEvent

    db.add(ActivityEvent(campaign_id=campaign_id or "", level=level, message=message[:390], details=details or {}))
    db.commit()
    log_action(f"gtm.{level}", f"campaign={campaign_id} {message[:220]}")


def runtime_settings(db: Session) -> dict[str, Any]:
    from .models import IntegrationSetting

    row = db.get(IntegrationSetting, "app_settings")
    cfg = dict(DEFAULT_SETTINGS)
    if row and isinstance(row.config, dict):
        cfg.update({k: v for k, v in row.config.items() if k in DEFAULT_SETTINGS})
    return cfg


def save_settings(db: Session, patch: dict[str, Any]) -> dict[str, Any]:
    from .models import IntegrationSetting

    cfg = runtime_settings(db)
    for key, value in patch.items():
        if key in DEFAULT_SETTINGS and value is not None:
            cfg[key] = value
    cfg["daily_limit_cap"] = max_daily_limit()
    cfg["min_icp_score"] = min_icp_score()
    row = db.get(IntegrationSetting, "app_settings")
    if row is None:
        row = IntegrationSetting(key="app_settings", config=cfg)
        db.add(row)
    else:
        row.config = cfg
    db.commit()
    return runtime_settings(db)


def bootstrap_state(db: Session) -> None:
    from .models import Campaign, IntegrationSetting

    save_settings(db, {})
    # Seed the example campaign ONLY when no campaigns exist at all, so once a
    # user deletes `mission-001`, restarting uvicorn never recreates it.
    has_any = int(db.scalar(select(func.count(Campaign.id))) or 0) > 0
    if not has_any:
        cap = max_daily_limit()
        db.add(
            Campaign(
                id=DEFAULT_CAMPAIGN_ID,
                name="Dubai Real Estate Agencies — ONEBOX",
                region="Dubai, UAE",
                country="UAE",
                city="Dubai",
                niches=["Real Estate Agencies", "Boutique Property Brokerages", "Luxury Property Agencies", "Property Management"],
                icp_criteria={"min_icp_score": min_icp_score(), "industry": "Real Estate", "segment": "Dubai real estate"},
                package=DEFAULT_PACKAGE if DEFAULT_PACKAGE in PACKAGES.get("packages", {}) else "Growth",
                daily_limit=min(20, cap),
                approved_templates=[],
                approval_record_id="",
                approved_instantly_campaign_id="",
                consent_basis="",
                status="draft",
                mode="mock",
            )
        )
        db.commit()
        log_activity(db, DEFAULT_CAMPAIGN_ID, "info", "Editable example campaign created (mock mode, no approvals yet).")


def is_emergency_stop(db: Session) -> bool:
    return bool(runtime_settings(db).get("emergency_stop", False))


def set_emergency_stop(db: Session, value: bool) -> None:
    from .models import Campaign, Job

    save_settings(db, {"emergency_stop": bool(value)})
    if value:
        now = utcnow()
        for c in db.scalars(select(Campaign).where(Campaign.status.in_(("running", "queued", "paused")))).all():
            c.status = "stopped"
            c.stopped_at = now
            c.last_error = "Global emergency STOP activated by human"
        for j in db.scalars(select(Job).where(Job.status == "pending")).all():
            j.status = "skipped"
            j.error = "Global emergency STOP"
        db.commit()
        log_activity(db, "", "warning", "GLOBAL EMERGENCY STOP activated; all campaigns stopped and queued jobs skipped.")
    else:
        log_activity(db, "", "info", "Emergency STOP cleared by human admin; campaigns remain stopped until restarted.")


def enqueue_job(
    db: Session,
    campaign_id: str,
    job_type: str,
    key: str,
    payload: dict | None = None,
    lead_id: int | None = None,
    run_after: datetime | None = None,
) -> bool:
    from .models import Job

    exists = db.scalar(select(Job.id).where(Job.idempotency_key == key))
    if exists:
        return False
    db.add(
        Job(
            campaign_id=campaign_id,
            job_type=job_type,
            lead_id=lead_id,
            payload=payload or {},
            idempotency_key=key,
            status="pending",
            run_after=run_after or utcnow(),
        )
    )
    db.commit()
    return True


def validate_campaign_approval(db: Session, campaign_id: str) -> dict[str, Any]:
    from .models import Approval

    path = APPROVED_DIR / f"{campaign_id}.json"
    record: dict[str, Any] = {}
    valid = False
    errors: list[str] = []
    if path.exists():
        valid, errors, record = validate_approval(path, POLICY)
        if record.get("campaign_id") != campaign_id:
            valid = False
            errors.append("campaign_id mismatch inside approval record")
    else:
        errors.append(f"No signed approval record at campaigns/approved/{campaign_id}.json")

    row = db.get(Approval, campaign_id)
    if row is None:
        row = Approval(campaign_id=campaign_id)
        db.add(row)
    row.record_path = str(path) if path.exists() else ""
    row.approval_identity = str(record.get("approval_identity", ""))
    row.expiry_date = str(record.get("expiry_date", ""))
    row.scope_market = str(record.get("market", ""))
    row.scope_industry = str(record.get("industry", ""))
    try:
        row.daily_sending_limit = int(record.get("daily_sending_limit", 0) or 0)
    except Exception:
        row.daily_sending_limit = 0
    row.status = "valid" if valid else "invalid"
    row.last_error = "; ".join(errors)[:800]
    row.validated_at = utcnow()
    db.commit()
    return {
        "valid": valid,
        "errors": errors,
        "campaign_id": record.get("campaign_id", campaign_id),
        "approval_identity": record.get("approval_identity", ""),
        "expiry_date": record.get("expiry_date", ""),
        "daily_sending_limit": record.get("daily_sending_limit", ""),
        "approved_sending_account": record.get("approved_sending_account", ""),
        "approved_instantly_campaign_id": record.get("approved_instantly_campaign_id", ""),
        "compliance_review_status": record.get("compliance_review_status", ""),
    }


def suppression_hit(db: Session, email: str = "", domain: str = "", lead_id: int | None = None) -> bool:
    from .models import Suppression

    candidates = {normalize_email(email), normalize_domain(domain)}
    candidates.discard("")
    if candidates:
        rows = db.scalars(select(Suppression).where(Suppression.email_or_domain.in_(candidates))).all()
        if rows:
            return True
    if lead_id is not None:
        if db.scalar(select(Suppression.id).where(Suppression.lead_id == lead_id)):
            return True
    if candidates and csv_check_suppressed(email, domain):
        return True
    return False


def sent_today(db: Session, campaign_id: str | None = None) -> int:
    from .models import EmailEvent

    day = utcnow().strftime("%Y-%m-%d")
    stmt = select(func.count(EmailEvent.id)).where(
        EmailEvent.event_type == "sent",
        EmailEvent.created_at >= datetime.strptime(day, "%Y-%m-%d"),
    )
    if campaign_id:
        stmt = stmt.where(EmailEvent.campaign_id == campaign_id)
    return int(db.scalar(stmt) or 0)


def auto_stop_check(db: Session, campaign_id: str) -> tuple[bool, str]:
    from .models import Campaign, EmailEvent

    counts = dict(
        db.execute(
            select(EmailEvent.event_type, func.count(EmailEvent.id))
            .where(EmailEvent.campaign_id == campaign_id)
            .group_by(EmailEvent.event_type)
        ).all()
    )
    sent = int(counts.get("sent", 0))
    delivered = int(counts.get("delivered", 0))
    bounced = int(counts.get("bounced", 0))
    complaints = int(counts.get("complaint", 0))
    auth_errors = int(counts.get("auth_failure", 0))
    comp = POLICY.get("compliance", {})
    threshold = float(comp.get("bounce_rate_stop_threshold_percent", 2))
    complaint_threshold = int(comp.get("complaint_stop_threshold", 1))
    denominator = delivered + bounced
    reason = ""
    if auth_errors and comp.get("stop_on_auth_failures", True):
        reason = "Authentication failure event; sending halted"
    elif complaints >= complaint_threshold:
        reason = f"Complaints ({complaints}) reached threshold ({complaint_threshold})"
    elif denominator > 0 and (bounced / denominator) * 100 > threshold:
        reason = f"Bounce rate {(bounced / denominator) * 100:.2f}% exceeds {threshold}%"
    if reason:
        c = db.get(Campaign, campaign_id)
        if c and c.status not in ("stopped",):
            c.status = "stopped"
            c.stopped_at = utcnow()
            c.last_error = reason
            db.commit()
            log_activity(db, campaign_id, "warning", f"Auto-stop triggered: {reason}")
        return False, reason
    return True, ""


def evaluate_send_gate(db: Session, campaign: Any, lead: Any, step: int, approval: dict | None = None) -> tuple[bool, list[str]]:
    """Fail-closed gate for any live or queued send. Returns (allowed, reasons)."""
    from .models import EmailEvent

    reasons: list[str] = []
    if is_emergency_stop(db):
        reasons.append("emergency_stop_active")
    if campaign.status != "running":
        reasons.append(f"campaign_status_{campaign.status}")
    ok_auto, auto_reason = auto_stop_check(db, campaign.id)
    if not ok_auto:
        reasons.append("auto_stop_threshold:" + auto_reason[:120])

    policy_limit = max_daily_limit()
    if campaign.daily_limit > policy_limit:
        reasons.append("daily_limit_exceeds_policy")
    if sent_today(db, campaign.id) >= min(policy_limit, campaign.daily_limit):
        reasons.append("daily_limit_reached")

    try:
        score = int(lead.icp_score or 0)
    except Exception:
        score = 0
    if score < min_icp_score():
        reasons.append("icp_below_min")
    email = normalize_email(lead.public_email)
    if not email:
        reasons.append("no_public_email")
    if not lead.email_source_url:
        reasons.append("no_email_source_url")
    if not (lead.source_urls or lead.website):
        reasons.append("no_source_evidence")
    if str(lead.contact_eligibility_status).lower() not in ELIGIBLE_VALUES:
        reasons.append("contact_eligibility_pending")
    if str(lead.email_verification_status).lower() not in VERIFIED_VALUES:
        reasons.append("email_verification_pending")
    if not lead.consent_basis or "public" in lead.consent_basis.lower():
        reasons.append("lawful_basis_unconfirmed")
    if suppression_hit(db, email, lead.domain, lead.id):
        reasons.append("suppressed")
    if lead.reply_status:
        reasons.append("stop_on_reply")
    if lead.outreach_status in ("opted_out", "suppressed", "bounced", "complained"):
        reasons.append("lead_blocked")

    idem = f"send:{campaign.id}:{lead.id}:{step}"
    if db.scalar(select(EmailEvent.id).where(EmailEvent.idempotency_key == idem)):
        reasons.append("already_sent_step")

    if campaign.mode == "live":
        appraisal = approval if approval is not None else validate_campaign_approval(db, campaign.id)
        if not appraisal.get("valid"):
            reasons.append("no_valid_signed_approval")
        daily = appraisal.get("daily_sending_limit")
        try:
            if daily and int(daily) > policy_limit:
                reasons.append("approval_limit_exceeds_policy")
        except Exception:
            reasons.append("invalid_approval_limit")
        if not appraisal.get("approved_sending_account"):
            reasons.append("no_authorised_sending_account")
        if not appraisal.get("approved_instantly_campaign_id") and not campaign.approved_instantly_campaign_id:
            reasons.append("no_approved_instantly_campaign_id")
        if not campaign.approved_templates:
            reasons.append("no_approved_templates")
    return (len(reasons) == 0), reasons


def campaign_metrics(db: Session, campaign_id: str | None = None) -> dict[str, int]:
    from .models import Campaign, EmailEvent, Job, Lead

    lead_stmt = select(Lead)
    ev_stmt = select(EmailEvent)
    job_stmt = select(func.count(Job.id)).where(Job.status == "pending")
    if campaign_id:
        lead_stmt = lead_stmt.where(Lead.campaign_id == campaign_id)
        ev_stmt = ev_stmt.where(EmailEvent.campaign_id == campaign_id)
        job_stmt = job_stmt.where(Job.campaign_id == campaign_id)
    leads = db.scalars(lead_stmt).all()
    events = db.scalars(ev_stmt).all()
    return {
        "leads_discovered": len(leads),
        "qualified_leads": sum(1 for l in leads if int(l.icp_score or 0) >= min_icp_score()),
        "emails_sent": sum(1 for e in events if e.event_type == "sent" and not (e.payload or {}).get("mock", False)),
        "mock_sends": sum(1 for e in events if e.event_type == "sent" and (e.payload or {}).get("mock", False)),
        "drafts_prepared": sum(1 for e in events if e.event_type == "draft_created"),
        "replies_received": sum(1 for e in events if e.event_type == "replied") or sum(1 for l in leads if l.reply_status),
        "positive_replies": sum(1 for l in leads if l.reply_status in POSITIVE_REPLIES),
        "meetings_booked": sum(1 for e in events if e.event_type == "meeting_booked")
        + sum(1 for l in leads if l.reply_status == "meeting_booked"),
        "bounces": sum(1 for e in events if e.event_type == "bounced"),
        "opt_outs": sum(1 for e in events if e.event_type == "opt_out"),
        "active_campaigns": int(
            db.scalar(select(func.count(Campaign.id)).where(Campaign.status.in_(("running", "queued", "paused")))) or 0
        )
        if not campaign_id
        else 0,
        "pending_jobs": int(db.scalar(job_stmt) or 0),
    }


def dashboard_data(db: Session) -> dict[str, Any]:
    from .models import ActivityEvent, Campaign, Job, Lead

    metrics = campaign_metrics(db)
    campaigns = db.scalars(select(Campaign).order_by(Campaign.updated_at.desc())).all()
    recent = db.scalars(select(ActivityEvent).order_by(ActivityEvent.created_at.desc()).limit(15)).all()
    approvals = {c.id: validate_campaign_approval(db, c.id) for c in campaigns}
    return {
        "mode": runtime_settings(db).get("mode", "mock"),
        "emergency_stop": is_emergency_stop(db),
        "metrics": metrics,
        "campaigns": [serialize_campaign(c, approvals.get(c.id)) for c in campaigns],
        "recent_activity": [serialize_event(a) for a in recent],
        "queue": {
            "pending": int(db.scalar(select(func.count(Job.id)).where(Job.status == "pending")) or 0),
            "running": int(db.scalar(select(func.count(Job.id)).where(Job.status == "running")) or 0),
            "failed": int(db.scalar(select(func.count(Job.id)).where(Job.status == "failed")) or 0),
            "done": int(db.scalar(select(func.count(Job.id)).where(Job.status == "done")) or 0),
        },
        "leads_by_status": [
            {"status": k or "none", "count": v}
            for k, v in db.execute(select(Lead.outreach_status, func.count(Lead.id)).group_by(Lead.outreach_status)).all()
        ],
    }


def serialize_campaign(c: Any, approval: dict | None = None) -> dict[str, Any]:
    return {
        "id": c.id,
        "name": c.name,
        "region": c.region,
        "country": c.country,
        "city": c.city,
        "niches": c.niches or [],
        "icp_criteria": c.icp_criteria or {},
        "package": c.package,
        "daily_limit": c.daily_limit,
        "approved_templates": c.approved_templates or [],
        "approval_record_id": c.approval_record_id,
        "approved_instantly_campaign_id": c.approved_instantly_campaign_id,
        "consent_basis": c.consent_basis,
        "status": c.status,
        "mode": c.mode,
        "last_error": c.last_error,
        "created_at": iso(c.created_at),
        "updated_at": iso(c.updated_at),
        "started_at": iso(c.started_at),
        "paused_at": iso(c.paused_at),
        "stopped_at": iso(c.stopped_at),
        "approval": approval,
    }


def serialize_lead(l: Any) -> dict[str, Any]:
    return {
        "id": l.id,
        "prospect_id": l.prospect_id,
        "campaign_id": l.campaign_id,
        "company_name": l.company_name,
        "website": l.website,
        "domain": l.domain,
        "region": l.region,
        "country": l.country,
        "city": l.city,
        "area": l.area,
        "industry": l.industry,
        "segment": l.segment,
        "public_email": l.public_email,
        "email_source_url": l.email_source_url,
        "phone": l.phone,
        "whatsapp": l.whatsapp,
        "linkedin_url": l.linkedin_url,
        "instagram_url": l.instagram_url,
        "facebook_url": l.facebook_url,
        "x_url": l.x_url,
        "source_urls": l.source_urls or [],
        "research_notes": l.research_notes or [],
        "audit_findings": l.audit_findings or {},
        "score_evidence": l.score_evidence or {},
        "icp_score": l.icp_score,
        "qualification_status": l.qualification_status,
        "audit_status": l.audit_status,
        "outreach_status": l.outreach_status,
        "reply_status": l.reply_status,
        "contact_eligibility_status": l.contact_eligibility_status,
        "email_verification_status": l.email_verification_status,
        "consent_basis": l.consent_basis,
        "last_contact_at": iso(l.last_contact_at),
        "reply_at": iso(l.reply_at),
        "created_at": iso(l.created_at),
        "updated_at": iso(l.updated_at),
    }


def serialize_event(e: Any) -> dict[str, Any]:
    return {
        "id": e.id,
        "campaign_id": e.campaign_id,
        "level": e.level,
        "message": e.message,
        "details": e.details or {},
        "created_at": iso(e.created_at),
    }


def serialize_job(j: Any) -> dict[str, Any]:
    return {
        "id": j.id,
        "campaign_id": j.campaign_id,
        "job_type": j.job_type,
        "lead_id": j.lead_id,
        "status": j.status,
        "attempts": j.attempts,
        "error": j.error,
        "run_after": iso(j.run_after),
        "created_at": iso(j.created_at),
        "updated_at": iso(j.updated_at),
    }
