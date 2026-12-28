"""Free Direct SMTP sender integration (plain-text only, no tracking pixels).

Uses Python's built-in `smtplib` + `email.message.EmailMessage` so it works with
Gmail (App Password), Zoho Mail, Hostinger/Namecheap/cPanel mailboxes, or any
standard SMTP relay at zero extra software cost.

Safety guarantees:
- Plain-text only (respects `turn_off_open_and_click_tracking` in campaign policy).
- Never logs or returns SMTP passwords or secrets.
- Fails closed if required SMTP environment variables are missing.
- Callers must ALWAYS pass `evaluate_send_gate()` and signed approval validation first.
"""
from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from typing import Any


def is_configured() -> bool:
    return all(
        os.getenv(k, "").strip()
        for k in ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM")
    )


def _config() -> dict[str, Any]:
    security = os.getenv("SMTP_SECURITY", "").strip().upper()
    port = int(os.getenv("SMTP_PORT", "587").strip() or "587")
    return {
        "host": os.getenv("SMTP_HOST", "").strip(),
        "port": port,
        "security": security or ("SSL" if port == 465 else "STARTTLS"),
        "username": os.getenv("SMTP_USERNAME", "").strip(),
        "password": os.getenv("SMTP_PASSWORD", "").strip(),
        "from_addr": os.getenv("SMTP_FROM", "").strip(),
        "use_tls": os.getenv("SMTP_USE_TLS", "true").strip().lower() not in ("0", "false", "no"),
    }


def check_auth(timeout: int = 12) -> tuple[bool, str]:
    """Verify SMTP login without sending any email."""
    if not is_configured():
        return False, "SMTP env vars missing (need SMTP_HOST, SMTP_USERNAME, SMTP_PASSWORD, SMTP_FROM)"
    cfg = _config()
    try:
        use_ssl = cfg["security"] == "SSL" or cfg["port"] == 465
        if use_ssl:
            server = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=timeout)
        else:
            server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=timeout)
        try:
            server.ehlo()
            if not use_ssl and cfg["use_tls"]:
                server.starttls()
                server.ehlo()
            server.login(cfg["username"], cfg["password"])
        finally:
            server.quit()
        return True, f"SMTP authenticated ({cfg['host']}:{cfg['port']})"
    except smtplib.SMTPAuthenticationError:
        return False, "SMTP authentication failed (check username/App Password)"
    except Exception as exc:
        return False, f"SMTP connection error: {type(exc).__name__}"


def send_email(
    to_email: str,
    subject: str,
    body_text: str,
    reply_to: str = "",
    attachments: list[tuple[str, bytes, str]] | None = None,
    timeout: int = 20,
) -> dict[str, Any]:
    """Send a single plain-text email over SMTP. Caller must enforce all send gates.

    Optional `attachments`: list of `(filename, raw_bytes, mime_type)` tuples.
    (Deliverability tip: avoid attachments on Step 1 cold emails.)
    """
    if not is_configured():
        raise RuntimeError("SMTP is not configured")
    to_clean = str(to_email or "").strip()
    if "@" not in to_clean:
        raise ValueError("Invalid recipient email")
    cfg = _config()

    msg = EmailMessage()
    msg["From"] = cfg["from_addr"]
    msg["To"] = to_clean
    msg["Subject"] = str(subject or "").strip()
    if reply_to:
        msg["Reply-To"] = reply_to.strip()
    # Plain-text only — no HTML body, no open/click tracking pixels.
    msg.set_content(str(body_text or ""))

    for fname, raw_bytes, mime in (attachments or []):
        if not raw_bytes:
            continue
        maintype, _, subtype = (mime or "application/octet-stream").partition("/")
        msg.add_attachment(raw_bytes, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=fname)

    use_ssl = cfg["security"] == "SSL" or cfg["port"] == 465
    if use_ssl:
        server = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=timeout)
    else:
        server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=timeout)
    try:
        server.ehlo()
        if not use_ssl and cfg["use_tls"]:
            server.starttls()
            server.ehlo()
        server.login(cfg["username"], cfg["password"])
        server.send_message(msg)
    finally:
        server.quit()

    return {"sent": True, "transport": "smtp", "host": cfg["host"], "from": cfg["from_addr"]}
