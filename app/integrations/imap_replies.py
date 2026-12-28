"""Read-only IMAP Reply & Bounce Checker for GoDaddy Titan (and standard IMAP).

Uses existing `SMTP_USERNAME` / `SMTP_PASSWORD` at zero extra cost.
- Opens `INBOX` strictly `readonly=True` (never marks read, moves, or deletes mail).
- Matches only messages related to known leads in the database.
- Feeds replies, STOP/unsubscribes, and bounces into `CampaignTrackingAgent`
  (idempotent by Message-ID hash; stops all pending follow-ups automatically).
"""
from __future__ import annotations

import email
import hashlib
import imaplib
import os
import re
from email.header import decode_header
from email.utils import parseaddr
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

OPT_OUT_WORDS = ("stop", "unsubscribe", "remove me", "opt out", "opt-out", "do not email", "don't email")
BOUNCE_SENDERS = ("mailer-daemon", "postmaster", "mail delivery subsystem", "delivery status")
EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")


def _imap_host() -> str:
    explicit = os.getenv("IMAP_HOST", "").strip()
    if explicit:
        return explicit
    smtp_host = os.getenv("SMTP_HOST", "").strip().lower()
    if "secureserver.net" in smtp_host:
        return "imap.secureserver.net"
    if "titan.email" in smtp_host:
        return "imap.titan.email"
    if "gmail.com" in smtp_host:
        return "imap.gmail.com"
    if "zoho." in smtp_host:
        return "imap.zoho.com"
    return smtp_host.replace("smtp.", "imap.", 1) if smtp_host.startswith("smtp.") else ""


def _decode_str(value: Any) -> str:
    if not value:
        return ""
    parts = decode_header(str(value))
    out: list[str] = []
    for chunk, enc in parts:
        if isinstance(chunk, bytes):
            out.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(str(chunk))
    return "".join(out)


def _extract_plain_body(msg: email.message.Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition") or "").lower():
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace")[:2000]
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")[:2000]
    return ""


def check_inbox(db: Session, max_scan: int = 50, timeout: int = 15) -> dict[str, Any]:
    """Scan recent inbox messages read-only and record replies, opt-outs, and bounces."""
    from ..agents.campaign_tracking import CampaignTrackingAgent
    from ..models import Lead

    host = _imap_host()
    port = int(os.getenv("IMAP_PORT", "993").strip() or "993")
    user = os.getenv("SMTP_USERNAME", "").strip()
    pw = os.getenv("SMTP_PASSWORD", "").strip()
    if not host or not user or not pw:
        return {"ok": False, "error": "IMAP/SMTP credentials missing", "scanned": 0, "replies": 0, "opt_outs": 0, "bounces": 0}

    leads = db.scalars(select(Lead).where(Lead.public_email != "")).all()
    lead_by_email = {str(l.public_email).strip().lower(): l for l in leads if l.public_email}
    if not lead_by_email:
        return {"ok": True, "host": host, "scanned": 0, "replies": 0, "opt_outs": 0, "bounces": 0, "note": "No leads with emails yet."}

    tracker = CampaignTrackingAgent()
    scanned = 0
    counts = {"replies": 0, "opt_outs": 0, "bounces": 0}
    duplicates = 0

    try:
        conn = imaplib.IMAP4_SSL(host, port, timeout=timeout)
        try:
            conn.login(user, pw)
            conn.select("INBOX", readonly=True)
            typ, data = conn.search(None, "ALL")
            if typ != "OK" or not data or not data[0]:
                return {"ok": True, "host": host, "scanned": 0, **counts}
            msg_ids = data[0].split()[-max(1, min(100, int(max_scan))):]
            for mid in reversed(msg_ids):
                f_typ, f_data = conn.fetch(mid, "(RFC822)")
                if f_typ != "OK" or not f_data or not isinstance(f_data[0], tuple):
                    continue
                scanned += 1
                msg = email.message_from_bytes(f_data[0][1])
                raw_from = _decode_str(msg.get("From"))
                from_addr = parseaddr(raw_from)[1].strip().lower()
                subject = _decode_str(msg.get("Subject"))
                body = _extract_plain_body(msg)
                msg_id_hdr = str(msg.get("Message-ID") or "").strip()
                event_key = "imap:" + hashlib.sha256(f"{msg_id_hdr}|{from_addr}|{subject}".encode("utf-8", errors="ignore")).hexdigest()[:32]

                low_from = raw_from.lower()
                low_sub = subject.lower()
                low_body = body.lower()

                is_bounce = any(b in low_from or b in low_sub for b in BOUNCE_SENDERS)
                matched_lead = None
                event_type = ""

                if is_bounce:
                    found_emails = [e.lower() for e in EMAIL_RE.findall(body)]
                    for addr in found_emails:
                        if addr in lead_by_email:
                            matched_lead = lead_by_email[addr]
                            event_type = "bounced"
                            break
                elif from_addr in lead_by_email:
                    matched_lead = lead_by_email[from_addr]
                    if any(w in low_body[:400] for w in OPT_OUT_WORDS):
                        event_type = "opt_out"
                    else:
                        event_type = "replied"

                if not matched_lead or not event_type:
                    continue

                res = tracker.process_event(
                    db,
                    matched_lead.campaign_id,
                    event_type,
                    {
                        "email": matched_lead.public_email,
                        "subject": subject[:200],
                        "body": body[:600],
                        "source": "imap",
                    },
                    event_key,
                )
                if res.get("processed"):
                    if event_type == "replied":
                        counts["replies"] += 1
                    elif event_type == "opt_out":
                        counts["opt_outs"] += 1
                    elif event_type == "bounced":
                        counts["bounces"] += 1
                else:
                    duplicates += 1
        finally:
            try:
                conn.logout()
            except Exception:
                pass
    except Exception as exc:
        return {"ok": False, "host": host, "error": f"IMAP error: {type(exc).__name__}", "scanned": scanned, **counts}

    return {"ok": True, "host": host, "scanned": scanned, "duplicates": duplicates, **counts}
