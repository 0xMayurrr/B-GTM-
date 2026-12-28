"""Multi-business 5-Paid-Client Mission Tracker & Sales Pipeline analytics.

Works for ANY business/product configured in campaigns (not hardcoded to ONEBOX).
Zero DB schema migrations required: stores explicit human-recorded pipeline stage,
transition history, and collected revenue inside `lead.score_evidence["pipeline"]`.

Strict truthfulness:
- NEVER counts a positive reply, meeting, or proposal as a paying client.
- NEVER simulates revenue, clients, or conversion rates.
- NEVER modifies protected policy, pricing, ICP, or approval records.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

PIPELINE_STAGES: tuple[str, ...] = (
    "discovered",
    "researched",
    "qualified",
    "approved",
    "contacted",
    "replied",
    "interested",
    "meeting",
    "proposal",
    "won",
    "lost",
)

DEFAULT_TARGET_CLIENTS = 5


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def infer_pipeline_stage(lead: Any) -> str:
    """Derive current pipeline stage cleanly from explicit stage or verified lead events."""
    ev = lead.score_evidence if isinstance(lead.score_evidence, dict) else {}
    pipe = ev.get("pipeline") if isinstance(ev.get("pipeline"), dict) else {}
    explicit = str(pipe.get("stage") or "").strip().lower()
    if explicit in PIPELINE_STAGES:
        return explicit

    rep = str(lead.reply_status or "").lower()
    out = str(lead.outreach_status or "").lower()
    if rep == "meeting_booked" or out == "meeting_booked":
        return "meeting"
    if rep == "positive":
        return "interested"
    if rep == "replied" or out == "replied":
        return "replied"
    if out in ("sent", "queued_in_instantly"):
        return "contacted"
    if str(lead.contact_eligibility_status or "").lower() == "eligible" and str(lead.email_verification_status or "").lower() == "valid":
        return "approved"
    if out == "qualified" or int(lead.icp_score or 0) >= 80:
        return "qualified"
    if str(lead.audit_status or "").lower() == "ok":
        return "researched"
    return "discovered"


def get_pipeline_info(lead: Any) -> dict[str, Any]:
    ev = lead.score_evidence if isinstance(lead.score_evidence, dict) else {}
    pipe = ev.get("pipeline") if isinstance(ev.get("pipeline"), dict) else {}
    return {
        "stage": infer_pipeline_stage(lead),
        "deal_value_usd": float(pipe.get("deal_value_usd") or 0.0),
        "revenue_collected_usd": float(pipe.get("revenue_collected_usd") or 0.0),
        "lost_reason": str(pipe.get("lost_reason") or ""),
        "history": list(pipe.get("history") or [])[-20:],
    }


def apply_pipeline_transition(
    lead: Any,
    new_stage: str,
    reason: str = "",
    deal_value_usd: float | None = None,
    revenue_collected_usd: float | None = None,
) -> dict[str, Any]:
    """Update a lead's pipeline stage with an auditable transition reason."""
    stage = str(new_stage or "").strip().lower()
    if stage not in PIPELINE_STAGES:
        raise ValueError(f"Invalid pipeline stage. Must be one of: {', '.join(PIPELINE_STAGES)}")

    ev = dict(lead.score_evidence) if isinstance(lead.score_evidence, dict) else {}
    pipe = dict(ev.get("pipeline")) if isinstance(ev.get("pipeline"), dict) else {}
    old_stage = infer_pipeline_stage(lead)

    history = list(pipe.get("history") or [])
    history.append(
        {
            "from": old_stage,
            "to": stage,
            "reason": str(reason or "").strip()[:240] or "Updated by admin",
            "at": _now_iso(),
        }
    )
    pipe["stage"] = stage
    pipe["history"] = history[-25:]
    if deal_value_usd is not None:
        pipe["deal_value_usd"] = max(0.0, float(deal_value_usd))
    if revenue_collected_usd is not None:
        pipe["revenue_collected_usd"] = max(0.0, float(revenue_collected_usd))
    if stage == "lost" and reason:
        pipe["lost_reason"] = str(reason).strip()[:240]
    ev["pipeline"] = pipe
    lead.score_evidence = ev

    # Keep top-level status fields aligned without falsifying sent/paid status.
    if stage == "meeting":
        lead.reply_status = "meeting_booked"
    elif stage == "interested":
        lead.reply_status = "positive"
    elif stage == "replied" and not lead.reply_status:
        lead.reply_status = "replied"
    elif stage in ("won", "lost", "proposal"):
        lead.outreach_status = stage
    return get_pipeline_info(lead)


def _pct(num: int, den: int) -> float:
    return round((num / den) * 100.0, 1) if den > 0 else 0.0


def compute_mission_report(
    campaigns: list[Any],
    leads: list[Any],
    target_clients: int = DEFAULT_TARGET_CLIENTS,
) -> dict[str, Any]:
    """Compute real, evidence-only 5-client mission metrics & optimization hints."""
    stage_counts = {s: 0 for s in PIPELINE_STAGES}
    strong_opps = 0
    actual_paid_clients = 0
    revenue_collected = 0.0
    contacted_count = 0
    replied_count = 0
    positive_count = 0
    meeting_count = 0
    proposal_count = 0
    lost_count = 0

    by_campaign: dict[str, dict[str, Any]] = {}
    for c in campaigns:
        crit = c.icp_criteria if isinstance(c.icp_criteria, dict) else {}
        product = str(crit.get("business_name") or crit.get("domain") or c.package or c.name)
        icp_label = str(crit.get("industry") or ", ".join((c.niches or [])[:2]) or c.region)
        by_campaign[c.id] = {
            "campaign_id": c.id,
            "name": c.name,
            "product": product,
            "icp": icp_label,
            "region": c.region,
            "status": c.status,
            "leads": 0,
            "strong_opps": 0,
            "contacted": 0,
            "positive": 0,
            "meetings": 0,
            "proposals": 0,
            "won": 0,
            "revenue_usd": 0.0,
        }

    for lead in leads:
        info = get_pipeline_info(lead)
        stage = info["stage"]
        stage_counts[stage] += 1

        ev = lead.score_evidence if isinstance(lead.score_evidence, dict) else {}
        report = ev.get("pain_point_report") if isinstance(ev.get("pain_point_report"), dict) else {}
        is_strong = report.get("opportunity_status") == "strong_opportunity"
        if is_strong:
            strong_opps += 1

        bucket = by_campaign.get(lead.campaign_id)
        if bucket:
            bucket["leads"] += 1
            if is_strong:
                bucket["strong_opps"] += 1

        if stage in ("contacted", "replied", "interested", "meeting", "proposal", "won", "lost") or lead.last_contact_at is not None:
            contacted_count += 1
            if bucket:
                bucket["contacted"] += 1
        if stage in ("replied", "interested", "meeting", "proposal", "won"):
            replied_count += 1
        if stage in ("interested", "meeting", "proposal", "won"):
            positive_count += 1
            if bucket:
                bucket["positive"] += 1
        if stage in ("meeting", "proposal", "won"):
            meeting_count += 1
            if bucket:
                bucket["meetings"] += 1
        if stage in ("proposal", "won"):
            proposal_count += 1
            if bucket:
                bucket["proposals"] += 1
        if stage == "won":
            actual_paid_clients += 1
            revenue_collected += info["revenue_collected_usd"]
            if bucket:
                bucket["won"] += 1
                bucket["revenue_usd"] += info["revenue_collected_usd"]
        if stage == "lost":
            lost_count += 1

    # Best-performing campaign / ICP / product (strictly from real recorded evidence).
    camp_rows = list(by_campaign.values())
    ranked = sorted(camp_rows, key=lambda r: (r["won"], r["revenue_usd"], r["meetings"], r["positive"], r["strong_opps"]), reverse=True)
    best = ranked[0] if ranked and (ranked[0]["won"] or ranked[0]["positive"] or ranked[0]["strong_opps"]) else None

    remaining_clients = max(0, int(target_clients) - actual_paid_clients)
    # Honest rough estimate: assume ~10% close from strong opportunities contacted.
    remaining_opps_needed = remaining_clients * 10 if remaining_clients > 0 else 0

    recs: list[str] = []
    if not leads:
        recs.append("Start a campaign or import a CSV to discover real SMBs with verified pain points.")
    elif strong_opps > 0 and contacted_count == 0:
        recs.append(f"You have {strong_opps} strong-opportunity lead(s) ready — review drafts and start outreach (email, WhatsApp, or cold call Excel).")
    if contacted_count >= 10 and replied_count == 0:
        recs.append("0 replies after 10+ contacted leads — tighten Line 1 observation, verify SPF/DKIM/DMARC, or test a new ICP/offer angle.")
    if positive_count > 0 and meeting_count == 0:
        recs.append(f"{positive_count} interested lead(s) not yet booked — reply quickly with 2 concrete call times.")
    if meeting_count > 0 and proposal_count == 0:
        recs.append(f"{meeting_count} meeting(s) held with 0 proposals logged — send clear scoped proposals with pricing.")
    if lost_count >= 3:
        recs.append(f"{lost_count} lost deal(s) recorded — review lost reasons to refine your ICP or offer.")
    for row in camp_rows:
        if row["contacted"] >= 20 and row["positive"] == 0:
            recs.append(f"Poor-performing campaign '{row['name']}': 0 positive replies after {row['contacted']} contacted — consider pausing or testing a new segment.")
    if not recs:
        recs.append("Keep contacting HOT (strong_opportunity) leads daily and log every reply, meeting, proposal, and won/lost outcome.")

    return {
        "target_paid_clients": int(target_clients),
        "actual_paid_clients": actual_paid_clients,
        "remaining_clients": remaining_clients,
        "remaining_opportunities_needed": remaining_opps_needed,
        "revenue_collected_usd": round(revenue_collected, 2),
        "strong_opportunities": strong_opps,
        "qualified_opportunities": stage_counts["qualified"] + stage_counts["approved"] + contacted_count,
        "contacted": contacted_count,
        "replies": replied_count,
        "positive_replies": positive_count,
        "meetings_booked": meeting_count,
        "proposals_sent": proposal_count,
        "lost": lost_count,
        "conversion_rates": {
            "reply_rate_pct": _pct(replied_count, contacted_count),
            "positive_of_replies_pct": _pct(positive_count, replied_count),
            "meeting_of_positive_pct": _pct(meeting_count, positive_count),
            "proposal_of_meeting_pct": _pct(proposal_count, meeting_count),
            "won_of_proposal_pct": _pct(actual_paid_clients, proposal_count),
        },
        "stage_counts": stage_counts,
        "best_performing": {
            "campaign": best["name"] if best else "",
            "product": best["product"] if best else "",
            "icp": best["icp"] if best else "",
        },
        "campaigns": camp_rows,
        "recommendations": recs,
    }
