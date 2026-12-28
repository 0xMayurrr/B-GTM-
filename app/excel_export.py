"""Clean, sales-ready Excel (.xlsx) export for cold calling, email & WhatsApp outreach.

Uses `openpyxl` (already installed). Never fabricates contact info or claims.
"""
from __future__ import annotations

import io
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def _clean_phone_digits(raw: str) -> str:
    digits = re.sub(r"\D+", "", str(raw or ""))
    if len(digits) == 10 and digits[0] in "6789":
        # Common Indian mobile format without country code.
        return "91" + digits
    return digits


def _whatsapp_url(phone: str, whatsapp: str, draft_text: str = "") -> str:
    wa = str(whatsapp or "").strip()
    if wa.startswith(("http://", "https://")):
        base = wa
    else:
        digits = _clean_phone_digits(wa or phone)
        if len(digits) < 8:
            return ""
        base = f"https://wa.me/{digits}"
    if draft_text:
        sep = "&" if "?" in base else "?"
        return f"{base}{sep}text={quote(draft_text[:450])}"
    return base


def _priority_label(opp_status: str) -> str:
    return {
        "strong_opportunity": "HOT",
        "moderate_opportunity": "WARM",
        "excluded_already_strong": "SKIP",
        "pending_audit": "CHECK",
    }.get(opp_status, "REVIEW")


def build_whatsapp_pitch(lead: Any, report: dict[str, Any], campaign_brand: str = "BUILDICY") -> str:
    """Short, respectful, human-reviewed WhatsApp opening message."""
    problems = report.get("problem_discovered") or []
    city = lead.city or "your area"
    if problems:
        issue = str(problems[0]).lower()
        return (
            f"Hi {lead.company_name} team, I checked your site ({lead.website or lead.domain}) "
            f"and noticed {issue}. At {campaign_brand}, we help businesses in {city} fix this "
            f"to bring in more enquiries. Can I share 2 quick ideas?"
        )
    return (
        f"Hi {lead.company_name} team, reaching out from {campaign_brand}. "
        f"Would it be okay if I shared 2 quick ideas to grow online enquiries in {city}?"
    )


def build_leads_workbook(
    leads: list[Any],
    drafts_by_lead: dict[int, dict[str, Any]] | None = None,
    campaigns_by_id: dict[str, Any] | None = None,
) -> bytes:
    """Build a styled two-sheet `.xlsx` workbook and return raw bytes."""
    drafts_by_lead = drafts_by_lead or {}
    campaigns_by_id = campaigns_by_id or {}

    wb = Workbook()
    ws = wb.active
    ws.title = "Cold Call & Outreach"

    headers = [
        "Priority",
        "Business Name",
        "Industry",
        "Location",
        "Website",
        "Public Email",
        "Email Verified",
        "Email Source URL",
        "Phone",
        "WhatsApp",
        "WhatsApp Click Link",
        "LinkedIn",
        "Instagram",
        "ICP Score",
        "Opportunity Status",
        "Gaps Count",
        "Solution Fit",
        "Buying Intent",
        "What They Need (Verified Problems)",
        "Recommended Services",
        "Why Approach Them",
        "Cold Call Opening / Pitch Angle",
        "Email Subject (Draft)",
        "Email Body (Draft)",
        "LinkedIn Note (Draft)",
        "Call Outcome",
        "Sales Notes",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="111827", end_color="111827", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    wrap_top = Alignment(vertical="top", wrap_text=True)

    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", horizontal="center", wrap_text=True)
    ws.row_dimensions[1].height = 30

    hot_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    warm_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    skip_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")

    stats = {
        "total": len(leads),
        "hot": 0,
        "warm": 0,
        "skip": 0,
        "with_email": 0,
        "with_phone": 0,
        "with_whatsapp": 0,
        "with_linkedin": 0,
        "with_email_draft": 0,
    }

    for lead in leads:
        evidence = lead.score_evidence if isinstance(lead.score_evidence, dict) else {}
        report = evidence.get("pain_point_report") or {}
        opp_status = str(report.get("opportunity_status") or "pending_audit")
        priority = _priority_label(opp_status)
        if priority == "HOT":
            stats["hot"] += 1
        elif priority == "WARM":
            stats["warm"] += 1
        elif priority == "SKIP":
            stats["skip"] += 1

        if lead.public_email:
            stats["with_email"] += 1
        if lead.phone:
            stats["with_phone"] += 1
        if lead.whatsapp or lead.phone:
            stats["with_whatsapp"] += 1
        if lead.linkedin_url:
            stats["with_linkedin"] += 1

        camp = campaigns_by_id.get(lead.campaign_id)
        crit = (getattr(camp, "icp_criteria", None) or {}) if camp else {}
        domain = str(crit.get("domain") or "").lower()
        brand = str(crit.get("business_name") or (domain if domain and "buildicy.com" not in domain else "BUILDICY")).strip()

        lead_drafts = drafts_by_lead.get(lead.id) or {}
        email_draft = lead_drafts.get("email") or {}
        li_draft = lead_drafts.get("linkedin") or {}
        if email_draft:
            stats["with_email_draft"] += 1

        wa_pitch = build_whatsapp_pitch(lead, report, campaign_brand=brand)
        wa_link = _whatsapp_url(lead.phone or "", lead.whatsapp or "", wa_pitch)
        location = ", ".join(p for p in [lead.area, lead.city, lead.country] if p)

        problems_list = report.get("problem_discovered") or []
        services_list = report.get("recommended_services") or []
        pain_ev = report.get("pain_point_evidence") or {}
        sol_fit = report.get("solution_fit") or {}
        buy_int = report.get("buying_intent") or {}

        row_values = [
            priority,
            lead.company_name or "",
            lead.industry or "",
            location,
            lead.website or "",
            lead.public_email or "",
            lead.email_verification_status or "",
            lead.email_source_url or "",
            lead.phone or "",
            lead.whatsapp or "",
            wa_link,
            lead.linkedin_url or "",
            lead.instagram_url or "",
            int(lead.icp_score or 0),
            opp_status,
            int(pain_ev.get("gap_count") or 0),
            str(sol_fit.get("label") or ""),
            str(buy_int.get("label") or "Unknown"),
            "\n".join(f"• {p}" for p in problems_list),
            ", ".join(services_list),
            str(report.get("why_approach") or report.get("excluded_reason") or ""),
            str(report.get("opening_angle") or ""),
            str(email_draft.get("subject") or ""),
            str(email_draft.get("body") or ""),
            str(li_draft.get("body") or ""),
            "",  # Call Outcome (for sales rep)
            "",  # Sales Notes (for sales rep)
        ]
        ws.append(row_values)
        r_idx = ws.max_row
        for c_idx in range(1, len(headers) + 1):
            ws.cell(row=r_idx, column=c_idx).alignment = wrap_top
        p_cell = ws.cell(row=r_idx, column=1)
        p_cell.font = Font(bold=True, size=10)
        p_cell.alignment = Alignment(vertical="top", horizontal="center")
        if priority == "HOT":
            p_cell.fill = hot_fill
        elif priority == "WARM":
            p_cell.fill = warm_fill
        elif priority == "SKIP":
            p_cell.fill = skip_fill

    # Sensible column widths
    widths = [
        10, 28, 18, 22, 28, 28, 15, 28, 17, 17, 28, 26, 26,
        10, 20, 10, 12, 18, 36, 26, 36, 38, 28, 42, 34, 16, 24,
    ]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, ws.max_row)}"

    # Summary sheet
    s_ws = wb.create_sheet(title="Summary")
    s_ws.append(["Metric", "Count"])
    s_ws.cell(row=1, column=1).fill = header_fill
    s_ws.cell(row=1, column=2).fill = header_fill
    s_ws.cell(row=1, column=1).font = header_font
    s_ws.cell(row=1, column=2).font = header_font
    summary_rows = [
        ("Exported At (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")),
        ("Total Leads Exported", stats["total"]),
        ("HOT (Strong Opportunity, 4+ gaps)", stats["hot"]),
        ("WARM (Moderate Opportunity, 2–3 gaps)", stats["warm"]),
        ("SKIP (Already Strong, 0–1 gaps)", stats["skip"]),
        ("Leads with Public Email", stats["with_email"]),
        ("Leads with Phone Number", stats["with_phone"]),
        ("Leads with WhatsApp Click Link", stats["with_whatsapp"]),
        ("Leads with LinkedIn URL", stats["with_linkedin"]),
        ("Leads with Email Draft Ready", stats["with_email_draft"]),
    ]
    for k, v in summary_rows:
        s_ws.append([k, v])
    s_ws.column_dimensions["A"].width = 38
    s_ws.column_dimensions["B"].width = 24

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
