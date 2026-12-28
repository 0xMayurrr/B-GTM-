"""ONEBOX GTM FastAPI application."""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .auth import create_token, get_role, require_admin, verify_password
from .config import PACKAGES, POLICY, PROJECT_ROOT, max_daily_limit, min_icp_score
from .db import get_db, init_db
from .integrations import status as integration_status
from .models import ActivityEvent, Approval, Campaign, EmailEvent, Job, Lead, Suppression, WebhookEvent
from .orchestrator import pause_campaign, start_campaign, stop_campaign
from .schemas import (
    ApprovalValidateRequest,
    CampaignCreate,
    CampaignUpdate,
    IcpFromUrlRequest,
    LeadUpdate,
    LoginRequest,
    ModelPoolUpdate,
    ModelProbeRequest,
    PipelineUpdate,
    SettingsUpdate,
    SuppressionCreate,
)
from .services import (
    campaign_metrics,
    dashboard_data,
    log_activity,
    runtime_settings,
    save_settings,
    serialize_campaign,
    serialize_event,
    serialize_job,
    serialize_lead,
    set_emergency_stop,
    validate_campaign_approval,
)

app = FastAPI(title="ONEBOX GTM", version="1.0.0", docs_url="/api/docs", redoc_url=None)


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/api/health")
def health(db: Session = Depends(get_db)) -> dict[str, Any]:
    s = runtime_settings(db)
    return {
        "ok": True,
        "mode": s.get("mode", "mock"),
        "emergency_stop": bool(s.get("emergency_stop", False)),
        "worker": "external_process (python -m app.worker)",
        "live_sending_enabled": False,
    }


@app.post("/api/auth/login")
def login(body: LoginRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    if not verify_password(body.password):
        raise HTTPException(status_code=401, detail="Invalid password")
    log_activity(db, "", "info", "Admin authenticated")
    return {"token": create_token("admin"), "role": "admin"}


@app.get("/api/auth/me")
def me(role: str = Depends(get_role)) -> dict[str, Any]:
    return {"role": role}


@app.get("/api/dashboard")
def dashboard(db: Session = Depends(get_db), _role: str = Depends(get_role)) -> dict[str, Any]:
    return dashboard_data(db)


@app.get("/api/mission")
def mission_overview(target_clients: int = 5, db: Session = Depends(get_db), _role: str = Depends(get_role)) -> dict[str, Any]:
    from .mission import compute_mission_report

    campaigns = db.scalars(select(Campaign)).all()
    leads = db.scalars(select(Lead)).all()
    return compute_mission_report(campaigns, leads, target_clients=max(1, min(100, int(target_clients))))


@app.patch("/api/leads/{lead_id}/pipeline")
def update_lead_pipeline(lead_id: int, body: PipelineUpdate, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    from .mission import apply_pipeline_transition

    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    try:
        info = apply_pipeline_transition(
            lead,
            new_stage=body.stage,
            reason=body.reason,
            deal_value_usd=body.deal_value_usd,
            revenue_collected_usd=body.revenue_collected_usd,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    log_activity(db, lead.campaign_id, "info", f"Pipeline {lead.company_name} -> {info['stage']} ({body.reason or 'admin update'})")
    return {"ok": True, "lead_id": lead_id, "pipeline": info}


@app.get("/api/workflow")
def workflow_status(campaign_id: str = "", db: Session = Depends(get_db), _role: str = Depends(get_role)) -> dict[str, Any]:
    """Live per-agent job counts, failures, and recent jobs for the visual Workflow view."""
    from .model_router import get_pool_snapshot

    job_stmt = select(Job)
    if campaign_id:
        job_stmt = job_stmt.where(Job.campaign_id == campaign_id)
    all_jobs = db.scalars(job_stmt.order_by(Job.id.desc()).limit(400)).all()

    stage_map: dict[str, dict[str, Any]] = {}
    stages = [
        ("market_research", "Market Research Agent", "market-researcher"),
        ("discover", "Lead Discovery Agent", "lead-discovery"),
        ("audit", "Website Audit Agent", "website-audit"),
        ("qualify", "Qualification Agent", "qualification"),
        ("personalise", "Outreach Drafts Agent", "outreach-personalisation"),
        ("sync_crm", "CRM Sync Agent", "crm"),
        ("send", "Send Gate / Tracking", "campaign-tracking"),
    ]
    for jtype, label, agent_key in stages:
        stage_map[jtype] = {
            "job_type": jtype,
            "label": label,
            "agent": agent_key,
            "pending": 0,
            "running": 0,
            "done": 0,
            "failed": 0,
            "skipped": 0,
            "last_error": "",
            "status": "idle",
        }

    failures: list[dict[str, Any]] = []
    for j in all_jobs:
        bucket = j.job_type
        if bucket == "followup":
            bucket = "personalise"
        elif bucket == "track_replies":
            bucket = "send"
        if bucket in stage_map:
            st = j.status if j.status in ("pending", "running", "done", "failed", "skipped") else "pending"
            stage_map[bucket][st] += 1
            if j.error and not stage_map[bucket]["last_error"] and st in ("failed", "skipped", "pending"):
                stage_map[bucket]["last_error"] = str(j.error)[:200]
        if j.status == "failed" or (j.error and j.status in ("skipped",)):
            failures.append(serialize_job(j))

    for s in stage_map.values():
        if s["running"] > 0:
            s["status"] = "running"
        elif s["failed"] > 0 and s["pending"] == 0:
            s["status"] = "failed"
        elif s["pending"] > 0:
            s["status"] = "pending"
        elif s["done"] > 0:
            s["status"] = "done"
        else:
            s["status"] = "idle"

    pool = get_pool_snapshot(db)
    assigned_by_agent = {a["agent"]: a.get("assigned_model", "") for a in (pool.get("agents") or [])}
    ordered_stages = []
    for jtype, _, agent_key in stages:
        item = stage_map[jtype]
        item["assigned_model"] = assigned_by_agent.get(agent_key, "")
        ordered_stages.append(item)

    return {
        "campaign_id": campaign_id,
        "stages": ordered_stages,
        "failures": failures[:20],
        "recent_jobs": [serialize_job(j) for j in all_jobs[:25]],
        "active_model": pool.get("active_model", ""),
        "provider_status": pool.get("provider_status", {}),
    }


@app.get("/api/campaigns")
def list_campaigns(db: Session = Depends(get_db), _role: str = Depends(get_role)) -> list[dict[str, Any]]:
    rows = db.scalars(select(Campaign).order_by(Campaign.updated_at.desc())).all()
    approvals = {c.id: validate_campaign_approval(db, c.id) for c in rows}
    return [serialize_campaign(c, approvals.get(c.id)) for c in rows]


@app.post("/api/campaigns", status_code=201)
def create_campaign(body: CampaignCreate, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    if db.get(Campaign, body.id):
        raise HTTPException(status_code=409, detail="Campaign ID already exists")
    c = Campaign(
        id=body.id,
        name=body.name,
        region=body.region,
        country=body.country,
        city=body.city,
        niches=body.niches,
        icp_criteria=body.icp_criteria,
        package=body.package,
        daily_limit=min(body.daily_limit, max_daily_limit()),
        approved_templates=body.approved_templates,
        consent_basis=body.consent_basis,
        status="draft",
        mode="mock",
    )
    db.add(c)
    db.commit()
    log_activity(db, c.id, "info", f"Campaign created: {c.name} ({c.region}, {', '.join(c.niches)})")
    return serialize_campaign(c, validate_campaign_approval(db, c.id))


@app.get("/api/campaigns/{campaign_id}")
def get_campaign(campaign_id: str, db: Session = Depends(get_db), _role: str = Depends(get_role)) -> dict[str, Any]:
    c = db.get(Campaign, campaign_id)
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return serialize_campaign(c, validate_campaign_approval(db, campaign_id))


@app.put("/api/campaigns/{campaign_id}")
def update_campaign(campaign_id: str, body: CampaignUpdate, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    c = db.get(Campaign, campaign_id)
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found")
    data = body.model_dump(exclude_unset=True)
    if "daily_limit" in data and data["daily_limit"] is not None:
        data["daily_limit"] = min(int(data["daily_limit"]), max_daily_limit())
    if "package" in data and data["package"] not in PACKAGES.get("packages", {}):
        raise HTTPException(status_code=400, detail="Unknown package")
    for k, v in data.items():
        setattr(c, k, v)
    db.commit()
    log_activity(db, c.id, "info", "Campaign settings updated by admin")
    return serialize_campaign(c, validate_campaign_approval(db, c.id))


@app.delete("/api/campaigns/{campaign_id}")
def delete_campaign(campaign_id: str, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    from sqlalchemy import delete as sa_delete

    c = db.get(Campaign, campaign_id)
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if c.status in ("running", "paused", "queued"):
        raise HTTPException(status_code=409, detail="Stop the campaign before deleting it")
    db.execute(sa_delete(EmailEvent).where(EmailEvent.campaign_id == campaign_id))
    db.execute(sa_delete(Job).where(Job.campaign_id == campaign_id))
    db.execute(sa_delete(Lead).where(Lead.campaign_id == campaign_id))
    db.execute(sa_delete(ActivityEvent).where(ActivityEvent.campaign_id == campaign_id))
    db.execute(sa_delete(Approval).where(Approval.campaign_id == campaign_id))
    db.delete(c)
    db.commit()
    log_activity(db, "", "info", f"Campaign {campaign_id} and its leads/jobs deleted by admin")
    return {"deleted": campaign_id}


@app.post("/api/campaigns/{campaign_id}/start")
def campaign_start(campaign_id: str, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    c = db.get(Campaign, campaign_id)
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if c.status == "running":
        return {"ok": True, "errors": [], "status": "running"}
    result = start_campaign(db, c)
    if not result["ok"]:
        return JSONResponse(status_code=409, content=result)
    return serialize_campaign(c, validate_campaign_approval(db, c.id))


@app.post("/api/campaigns/{campaign_id}/pause")
def campaign_pause(campaign_id: str, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    c = db.get(Campaign, campaign_id)
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if c.status == "running":
        pause_campaign(db, c)
    return serialize_campaign(c, validate_campaign_approval(db, c.id))


@app.post("/api/campaigns/{campaign_id}/resume")
def campaign_resume(campaign_id: str, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    c = db.get(Campaign, campaign_id)
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if c.status == "paused":
        result = start_campaign(db, c)
        if not result["ok"]:
            return JSONResponse(status_code=409, content=result)
    return serialize_campaign(c, validate_campaign_approval(db, c.id))


@app.post("/api/campaigns/{campaign_id}/stop")
def campaign_stop(campaign_id: str, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    c = db.get(Campaign, campaign_id)
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found")
    stop_campaign(db, c)
    return serialize_campaign(c, validate_campaign_approval(db, c.id))


@app.get("/api/campaigns/{campaign_id}/metrics")
def campaign_metrics_endpoint(campaign_id: str, db: Session = Depends(get_db), _role: str = Depends(get_role)) -> dict[str, Any]:
    if not db.get(Campaign, campaign_id):
        raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign_metrics(db, campaign_id)


@app.get("/api/campaigns/{campaign_id}/activity")
def campaign_activity(campaign_id: str, limit: int = 30, db: Session = Depends(get_db), _role: str = Depends(get_role)) -> list[dict[str, Any]]:
    rows = db.scalars(select(ActivityEvent).where(ActivityEvent.campaign_id == campaign_id).order_by(ActivityEvent.created_at.desc()).limit(min(limit, 100))).all()
    return [serialize_event(r) for r in rows]


@app.get("/api/campaigns/{campaign_id}/jobs")
def campaign_jobs(campaign_id: str, limit: int = 50, db: Session = Depends(get_db), _role: str = Depends(get_role)) -> list[dict[str, Any]]:
    rows = db.scalars(select(Job).where(Job.campaign_id == campaign_id).order_by(Job.created_at.desc()).limit(min(limit, 100))).all()
    return [serialize_job(r) for r in rows]


@app.get("/api/leads")
def list_leads(
    campaign_id: str = "",
    q: str = "",
    stage: str = "",
    min_score: int = 0,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
    _role: str = Depends(get_role),
) -> dict[str, Any]:
    stmt = select(Lead)
    count = select(func.count(Lead.id))
    if campaign_id:
        stmt = stmt.where(Lead.campaign_id == campaign_id)
        count = count.where(Lead.campaign_id == campaign_id)
    if stage:
        stmt = stmt.where(Lead.outreach_status == stage)
        count = count.where(Lead.outreach_status == stage)
    if min_score > 0:
        stmt = stmt.where(Lead.icp_score >= min_score)
        count = count.where(Lead.icp_score >= min_score)
    if q:
        like = f"%{q}%"
        cond = or_(Lead.company_name.ilike(like), Lead.website.ilike(like), Lead.domain.ilike(like), Lead.public_email.ilike(like), Lead.city.ilike(like))
        stmt = stmt.where(cond)
        count = count.where(cond)
    total = int(db.scalar(count) or 0)
    rows = db.scalars(stmt.order_by(Lead.icp_score.desc(), Lead.id).offset(max(0, offset)).limit(min(200, max(1, limit)))).all()
    return {"total": total, "rows": [serialize_lead(r) for r in rows]}


@app.post("/api/leads/import-csv")
async def import_leads_csv(
    campaign_id: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _role: str = Depends(require_admin),
) -> dict[str, Any]:
    """Import Apollo/spreadsheet CSV leads into a campaign and queue audits."""
    import csv as _csv
    import io as _io
    import re as _re
    from common import normalize_domain
    from .services import enqueue_job

    c = db.get(Campaign, campaign_id)
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found")

    raw = await file.read()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="CSV too large (max 5 MB)")
    try:
        text = raw.decode("utf-8-sig")
    except Exception:
        text = raw.decode("latin-1", errors="replace")

    reader = _csv.DictReader(_io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=422, detail="CSV has no header row")

    def _pick(row: dict[str, Any], *names: str) -> str:
        low_map = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
        for n in names:
            val = low_map.get(n.lower(), "")
            if val:
                return val
        return ""

    imported = 0
    skipped = 0
    new_lead_ids: list[int] = []
    for row in reader:
        name = _pick(row, "company_name", "company", "organization", "account name", "name", "business")
        website = _pick(row, "website", "company website", "url", "domain")
        email = _pick(row, "public_email", "email", "work email", "business email")
        phone = _pick(row, "phone", "company phone", "mobile", "telephone")
        city = _pick(row, "city", "location") or c.city
        country = _pick(row, "country") or c.country
        industry = _pick(row, "industry", "category") or (c.icp_criteria or {}).get("industry") or (c.niches or [""])[0]
        linkedin = _pick(row, "linkedin_url", "linkedin", "company linkedin url", "person linkedin url")

        if website and not website.startswith(("http://", "https://")):
            website = "https://" + website
        domain = normalize_domain(website) if website else ""
        if not name and domain:
            name = domain.split(".")[0].replace("-", " ").title()
        if not name:
            skipped += 1
            continue
        dedupe_key = domain or _re.sub(r"[^a-z0-9]", "", name.lower())
        if not dedupe_key or db.scalar(select(Lead.id).where(Lead.dedupe_key == dedupe_key)):
            skipped += 1
            continue
        lead = Lead(
            dedupe_key=dedupe_key,
            campaign_id=c.id,
            company_name=name[:200],
            website=website[:400],
            domain=domain[:200],
            region=c.region,
            country=country[:80],
            city=city[:80],
            industry=industry[:120],
            public_email=email[:200],
            email_source_url=(f"csv:{file.filename or 'upload'}" if email else "")[:400],
            phone=phone[:80],
            linkedin_url=linkedin[:300],
            source_urls=[f"csv:{file.filename or 'upload'}"] + ([website] if website else []),
            research_notes=[f"Imported from CSV ({file.filename or 'upload'})"],
            audit_status="pending" if website else "no_website",
            outreach_status="discovered",
        )
        db.add(lead)
        db.flush()
        new_lead_ids.append(lead.id)
        imported += 1
    db.commit()

    for lid in new_lead_ids:
        enqueue_job(db, c.id, "audit", f"audit:{c.id}:{lid}", lead_id=lid)
    if new_lead_ids:
        enqueue_job(db, c.id, "qualify", f"qualify:{c.id}:csv_{len(new_lead_ids)}")
        enqueue_job(db, c.id, "sync_crm", f"sync_crm:{c.id}:csv_{len(new_lead_ids)}")
    log_activity(db, c.id, "info", f"CSV import: {imported} imported, {skipped} skipped from {file.filename or 'upload'}.")
    return {"ok": True, "imported": imported, "skipped": skipped, "campaign_id": c.id}


@app.get("/api/leads/export-xlsx")
def export_leads_xlsx(
    campaign_id: str = "",
    q: str = "",
    stage: str = "",
    min_score: int = 0,
    db: Session = Depends(get_db),
    _role: str = Depends(get_role),
) -> Response:
    """Download filtered leads as a styled, cold-call-ready Excel (.xlsx) workbook."""
    from .excel_export import build_leads_workbook

    stmt = select(Lead)
    if campaign_id:
        stmt = stmt.where(Lead.campaign_id == campaign_id)
    if stage:
        stmt = stmt.where(Lead.outreach_status == stage)
    if min_score > 0:
        stmt = stmt.where(Lead.icp_score >= min_score)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(
                Lead.company_name.ilike(like),
                Lead.website.ilike(like),
                Lead.domain.ilike(like),
                Lead.public_email.ilike(like),
                Lead.city.ilike(like),
            )
        )
    leads = db.scalars(stmt.order_by(Lead.icp_score.desc(), Lead.id)).all()

    drafts_by_lead: dict[int, dict[str, Any]] = {}
    lead_ids = [l.id for l in leads]
    if lead_ids:
        events = db.scalars(
            select(EmailEvent)
            .where(
                EmailEvent.lead_id.in_(lead_ids),
                EmailEvent.event_type.in_(("draft_created", "linkedin_draft_created")),
            )
            .order_by(EmailEvent.step, EmailEvent.id.desc())
        ).all()
        for ev in events:
            slot = drafts_by_lead.setdefault(ev.lead_id, {})
            if ev.event_type == "draft_created" and "email" not in slot:
                slot["email"] = {
                    "subject": ev.subject or "",
                    "body": str((ev.payload or {}).get("body") or ev.body_preview or ""),
                }
            elif ev.event_type == "linkedin_draft_created" and "linkedin" not in slot:
                slot["linkedin"] = {
                    "body": str((ev.payload or {}).get("body") or ev.body_preview or ""),
                }

    campaigns_by_id = {c.id: c for c in db.scalars(select(Campaign)).all()}
    xlsx_bytes = build_leads_workbook(leads, drafts_by_lead=drafts_by_lead, campaigns_by_id=campaigns_by_id)
    fname = f"onebox-leads-{campaign_id or 'all'}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/leads/{lead_id}")
def get_lead(lead_id: int, db: Session = Depends(get_db), _role: str = Depends(get_role)) -> dict[str, Any]:
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    events = db.scalars(select(EmailEvent).where(EmailEvent.lead_id == lead_id).order_by(EmailEvent.created_at.desc()).limit(30)).all()
    return {
        **serialize_lead(lead),
        "events": [
            {
                "id": e.id,
                "event_type": e.event_type,
                "step": e.step,
                "subject": e.subject,
                "body_preview": e.body_preview,
                "payload": e.payload if e.event_type != "draft_created" else {k: v for k, v in (e.payload or {}).items() if k != "body"},
                "created_at": e.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            for e in events
        ],
    }


@app.patch("/api/leads/{lead_id}")
def update_lead(lead_id: int, body: LeadUpdate, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(lead, k, v)
    db.commit()
    from .services import ELIGIBLE_VALUES, VERIFIED_VALUES, enqueue_job, utcnow

    if (
        str(lead.contact_eligibility_status).lower() in ELIGIBLE_VALUES
        and str(lead.email_verification_status).lower() in VERIFIED_VALUES
        and lead.consent_basis
    ):
        for step in (1, 2, 3):
            draft_key = f"draft:{lead.campaign_id}:{lead.id}:{step}"
            sent_key = f"send:{lead.campaign_id}:{lead.id}:{step}"
            has_draft = db.scalar(select(EmailEvent.id).where(EmailEvent.idempotency_key == draft_key))
            has_sent = db.scalar(select(EmailEvent.id).where(EmailEvent.idempotency_key == sent_key))
            if has_draft and not has_sent:
                enqueue_job(
                    db,
                    lead.campaign_id,
                    "send",
                    f"send:{lead.campaign_id}:{lead.id}:{step}:human_ready:{int(utcnow().timestamp())}",
                    lead_id=lead.id,
                    payload={"step": step},
                )
                break
    log_activity(db, lead.campaign_id, "info", f"Lead {lead.company_name} eligibility/notes updated by human")
    return serialize_lead(lead)


@app.delete("/api/leads/{lead_id}")
def delete_lead(lead_id: int, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    from sqlalchemy import delete as sa_delete

    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    name = lead.company_name
    cid = lead.campaign_id
    db.execute(sa_delete(EmailEvent).where(EmailEvent.lead_id == lead_id))
    db.execute(sa_delete(Job).where(Job.lead_id == lead_id))
    db.delete(lead)
    db.commit()
    log_activity(db, cid, "info", f"Lead {name} deleted by admin")
    return {"deleted": lead_id}


@app.post("/api/leads/{lead_id}/draft")
def generate_lead_draft(lead_id: int, step: int = 1, force: bool = False, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    from sqlalchemy import delete as sa_delete
    from .agents.outreach_personalisation import OutreachPersonalisationAgent

    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    if step not in (1, 2, 3):
        raise HTTPException(status_code=422, detail="step must be 1, 2, or 3")
    if force:
        draft_key = f"draft:{lead.campaign_id}:{lead.id}:{step}"
        db.execute(sa_delete(EmailEvent).where(EmailEvent.idempotency_key == draft_key))
        db.commit()
    res = OutreachPersonalisationAgent().run(db, lead, step=step)
    log_activity(db, lead.campaign_id, "info", f"Manual draft {'regenerated' if force else 'generated'} for {lead.company_name} (step {step}, ICP {lead.icp_score}).")
    return {"ok": True, **res}


@app.post("/api/leads/{lead_id}/linkedin-draft")
def generate_lead_linkedin_draft(lead_id: int, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    from .agents.outreach_personalisation import OutreachPersonalisationAgent

    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    res = OutreachPersonalisationAgent().generate_linkedin_note(db, lead)
    log_activity(db, lead.campaign_id, "info", f"LinkedIn note drafted for {lead.company_name}.")
    return {"ok": True, **res}


@app.post("/api/leads/{lead_id}/send-draft")
def send_reviewed_draft(lead_id: int, step: int = 1, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    """Send ONE human-reviewed email draft over configured SMTP with full fail-closed safety checks."""
    from .agents.campaign_tracking import CampaignTrackingAgent
    from .integrations import smtp as smtp_api
    from .services import is_emergency_stop, sent_today, suppression_hit, utcnow

    if is_emergency_stop(db):
        raise HTTPException(status_code=409, detail="Global emergency STOP is active")
    if step not in (1, 2, 3):
        raise HTTPException(status_code=422, detail="step must be 1, 2, or 3")
    if not smtp_api.is_configured():
        raise HTTPException(status_code=409, detail="SMTP is not configured")

    lead = db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    if not lead.public_email or "@" not in lead.public_email:
        raise HTTPException(status_code=422, detail="Lead has no valid public email")
    if suppression_hit(db, lead.public_email, lead.domain, lead.id):
        raise HTTPException(status_code=409, detail="Recipient is on suppression list")
    if str(lead.reply_status or "").lower() in ("replied", "positive", "opted_out", "meeting_booked"):
        raise HTTPException(status_code=409, detail=f"Stopped: lead status is '{lead.reply_status}'")
    if sent_today(db) >= max_daily_limit():
        raise HTTPException(status_code=429, detail=f"Daily sending limit reached ({max_daily_limit()}/day)")

    draft_key = f"draft:{lead.campaign_id}:{lead.id}:{step}"
    draft = db.scalar(select(EmailEvent).where(EmailEvent.idempotency_key == draft_key))
    if not draft:
        raise HTTPException(status_code=404, detail="No draft found for this step — generate a draft first")

    sent_key = f"send:{lead.campaign_id}:{lead.id}:{step}"
    if db.scalar(select(EmailEvent.id).where(EmailEvent.idempotency_key == sent_key)):
        raise HTTPException(status_code=409, detail="This draft step was already sent")

    body_text = str((draft.payload or {}).get("body") or draft.body_preview or "")
    low_body = body_text.lower()
    if "stop" not in low_body and "unsubscribe" not in low_body:
        raise HTTPException(status_code=422, detail="Draft missing plain-text opt-out line")

    try:
        smtp_res = smtp_api.send_email(
            to_email=lead.public_email,
            subject=draft.subject,
            body_text=body_text,
        )
    except Exception as exc:
        log_activity(db, lead.campaign_id, "error", f"Manual SMTP send failed for {lead.company_name}: {type(exc).__name__}")
        raise HTTPException(status_code=502, detail=f"SMTP send failed: {type(exc).__name__}")

    db.add(EmailEvent(
        campaign_id=lead.campaign_id,
        lead_id=lead.id,
        event_type="sent",
        step=step,
        subject=draft.subject,
        body_preview=body_text[:2000],
        idempotency_key=sent_key,
        payload={"transport": "smtp", "from": smtp_res.get("from", ""), "mock": False, "human_reviewed": True},
    ))
    lead.outreach_status = "sent"
    lead.last_contact_at = utcnow()
    db.commit()

    CampaignTrackingAgent().process_event(
        db,
        lead.campaign_id,
        "sent",
        {"step": step, "email": lead.public_email, "transport": "smtp", "human_reviewed": True},
        f"smtp-manual:{lead.campaign_id}:{lead.id}:{step}",
        create_event=False,
    )
    log_activity(db, lead.campaign_id, "info", f"Human-reviewed email SENT via SMTP to {lead.company_name} ({lead.public_email}, step {step}).")
    return {"ok": True, "sent": True, "to": lead.public_email, "step": step, "from": smtp_res.get("from", "")}


@app.post("/api/icp/from-url")
def icp_from_url(body: IcpFromUrlRequest, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    from .icp_builder import build_icp_from_url

    try:
        icp = build_icp_from_url(body.url, db=db)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not fetch website: {type(exc).__name__}")
    log_activity(db, "", "info", f"ICP generated from URL: {icp.get('domain', body.url)}")
    return icp


@app.get("/api/settings")
def get_settings(db: Session = Depends(get_db), _role: str = Depends(get_role)) -> dict[str, Any]:
    s = runtime_settings(db)
    return {
        "settings": s,
        "policy_limits": POLICY.get("limits", {}),
        "policy_permissions": POLICY.get("permissions", {}),
        "packages": PACKAGES.get("packages", {}),
        "integrations": integration_status.status_map(),
        "required_credentials": integration_status.required_credentials(),
    }


@app.put("/api/settings")
def put_settings(body: SettingsUpdate, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    patch = body.model_dump(exclude_unset=True)
    if "discovery_max_results" in patch and patch["discovery_max_results"] is not None:
        patch["discovery_max_results"] = max(1, min(60, int(patch["discovery_max_results"])))
    save_settings(db, patch)
    log_activity(db, "", "info", "Runtime settings updated by admin")
    return get_settings(db, _role=_role)


@app.post("/api/settings/test-integration/{name}")
def test_integration(name: str, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    from .integrations import instantly as instantly_api, sheets as sheets_api

    if name == "instantly":
        ok, msg = instantly_api.check_auth()
        return {"integration": name, "connected": ok, "message": msg}
    if name == "google_sheets":
        try:
            code = sheets_api.check()
            return {"integration": name, "connected": code == 0, "message": "Sheets check completed" if code == 0 else "Sheets credentials or access failed"}
        except Exception as exc:
            return {"integration": name, "connected": False, "message": str(exc)[:300]}
    if name == "google_maps":
        ok = bool(os.getenv("GOOGLE_MAPS_API_KEY", "").strip())
        return {"integration": name, "connected": ok, "message": "GOOGLE_MAPS_API_KEY configured" if ok else "GOOGLE_MAPS_API_KEY missing"}
    if name == "approval_signing":
        ok = bool(os.getenv("APPROVAL_SIGNING_KEY", "").strip())
        return {"integration": name, "connected": ok, "message": "APPROVAL_SIGNING_KEY configured" if ok else "APPROVAL_SIGNING_KEY missing"}
    if name == "opencode":
        from .integrations import opencode

        st = opencode.check_status()
        msg = f"transport={st['transport']}, free_models={st['free_models_count']}"
        if st.get("server_note"):
            msg += f" ({st['server_note']})"
        return {"integration": name, "connected": bool(st["connected"]), "message": msg}
    if name == "openstreetmap":
        return {"integration": name, "connected": True, "message": "OpenStreetMap Overpass API ready (free, no key required)"}
    if name == "smtp":
        from .integrations import smtp

        ok, msg = smtp.check_auth()
        return {"integration": name, "connected": ok, "message": msg}
    if name == "email_verification":
        from .integrations import hunter

        ok, msg = hunter.check_auth()
        return {"integration": name, "connected": ok, "message": msg}
    if name == "serper":
        from .integrations import serper

        ok, msg = serper.check_auth()
        return {"integration": name, "connected": ok, "message": msg}
    raise HTTPException(status_code=404, detail="Unknown integration")


@app.get("/api/models/pool")
def get_model_pool(db: Session = Depends(get_db), _role: str = Depends(get_role)) -> dict[str, Any]:
    from .model_router import get_pool_snapshot

    return get_pool_snapshot(db)


@app.put("/api/models/pool")
def put_model_pool(body: ModelPoolUpdate, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    from .model_router import get_pool_snapshot, save_router_config

    try:
        save_router_config(
            db,
            assignments=body.assignments,
            fallback_order=body.fallback_order,
            max_attempts=body.max_attempts,
            timeout_seconds=body.timeout_seconds,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    log_activity(db, "", "info", "AI Model Pool assignments updated by admin")
    return get_pool_snapshot(db)


@app.post("/api/models/pool/test")
def test_model_pool(body: ModelProbeRequest, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    from .integrations import opencode
    from .model_router import get_pool_snapshot, probe_model

    target = (body.model_id or opencode.FREE_MODEL_IDS[0]).strip()
    try:
        result = probe_model(db, target)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"result": result, "pool": get_pool_snapshot(db)}


@app.get("/api/approvals")
def list_approvals(db: Session = Depends(get_db), _role: str = Depends(get_role)) -> list[dict[str, Any]]:
    rows = db.scalars(select(Campaign)).all()
    return [{"campaign_id": c.id, **validate_campaign_approval(db, c.id)} for c in rows]


@app.get("/api/approvals/{campaign_id}")
def get_approval(campaign_id: str, db: Session = Depends(get_db), _role: str = Depends(get_role)) -> dict[str, Any]:
    return validate_campaign_approval(db, campaign_id)


@app.get("/api/suppression")
def list_suppression(db: Session = Depends(get_db), _role: str = Depends(get_role)) -> list[dict[str, Any]]:
    return [
        {"email_or_domain": s.email_or_domain, "reason": s.reason, "source": s.source, "added_by": s.added_by, "date_added": s.date_added.strftime("%Y-%m-%d")}
        for s in db.scalars(select(Suppression).order_by(Suppression.date_added.desc())).all()
    ]


@app.post("/api/suppression", status_code=201)
def add_suppression(body: SuppressionCreate, db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    val = body.email_or_domain.strip().lower()
    if db.scalar(select(Suppression.id).where(Suppression.email_or_domain == val)):
        return {"email_or_domain": val, "existing": True}
    db.add(Suppression(email_or_domain=val, reason=body.reason, source=body.source, notes=body.notes))
    db.commit()
    log_activity(db, "", "warning", f"Suppression added: {val} ({body.reason})")
    return {"email_or_domain": val, "existing": False}


@app.get("/api/activity")
def list_activity(limit: int = 50, db: Session = Depends(get_db), _role: str = Depends(get_role)) -> list[dict[str, Any]]:
    return [serialize_event(e) for e in db.scalars(select(ActivityEvent).order_by(ActivityEvent.created_at.desc()).limit(min(200, max(1, limit)))).all()]


@app.get("/api/events")
def list_events(limit: int = 50, db: Session = Depends(get_db), _role: str = Depends(get_role)) -> list[dict[str, Any]]:
    rows = db.scalars(select(EmailEvent).order_by(EmailEvent.created_at.desc()).limit(min(200, max(1, limit)))).all()
    return [
        {
            "id": e.id,
            "campaign_id": e.campaign_id,
            "lead_id": e.lead_id,
            "event_type": e.event_type,
            "step": e.step,
            "subject": e.subject,
            "created_at": e.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mock": bool((e.payload or {}).get("mock", False)),
        }
        for e in rows
    ]


@app.post("/api/safety/emergency-stop")
def emergency_stop(db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    set_emergency_stop(db, True)
    return {"emergency_stop": True}


@app.post("/api/safety/clear-emergency-stop")
def clear_emergency_stop(db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    set_emergency_stop(db, False)
    return {"emergency_stop": False}


@app.post("/api/replies/check")
def check_imap_replies(db: Session = Depends(get_db), _role: str = Depends(require_admin)) -> dict[str, Any]:
    from .integrations.imap_replies import check_inbox

    res = check_inbox(db, max_scan=50)
    if res.get("ok"):
        log_activity(
            db,
            "",
            "info",
            f"IMAP reply check ({res.get('host')}): scanned {res.get('scanned')}, "
            f"replies={res.get('replies')}, opt_outs={res.get('opt_outs')}, bounces={res.get('bounces')}.",
        )
    return res


@app.post("/api/webhooks/instantly")
async def instantly_webhook(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    expected = os.getenv("ONEBOX_WEBHOOK_TOKEN", "").strip()
    provided = request.headers.get("x-onebox-webhook-token", "").strip()
    if not expected or provided != expected:
        raise HTTPException(status_code=401, detail="Webhook token missing or invalid")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Payload must be an object")
    raw_type = str(payload.get("event_type") or payload.get("event") or payload.get("type") or "").lower()
    mapping = {
        "email_sent": "sent", "sent": "sent", "lead_added": "sent",
        "email_delivered": "delivered", "delivered": "delivered",
        "email_bounced": "bounced", "bounce": "bounced", "bounced": "bounced",
        "email_replied": "replied", "reply": "replied", "replied": "replied",
        "email_opted_out": "opt_out", "unsubscribe": "opt_out", "opt_out": "opt_out",
        "complaint": "complaint", "spam_complaint": "complaint",
        "meeting_booked": "meeting_booked", "auth_failure": "auth_failure",
    }
    event_type = mapping.get(raw_type, "")
    if not event_type:
        return {"processed": False, "reason": "unmapped_event", "event": raw_type}
    event_key = str(payload.get("event_id") or payload.get("id") or hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:40])
    campaign_id = str(payload.get("campaign_id") or "")
    if not campaign_id:
        first = db.scalar(select(Campaign.id).order_by(Campaign.updated_at.desc()))
        campaign_id = first or ""
    from .agents.campaign_tracking import CampaignTrackingAgent

    return CampaignTrackingAgent().process_event(db, campaign_id, event_type, payload, event_key)


STATIC_DIR = PROJECT_ROOT / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def index() -> FileResponse:
    path = STATIC_DIR / "index.html"
    if not path.exists():
        raise HTTPException(status_code=503, detail="Dashboard UI not built yet")
    return FileResponse(str(path))
