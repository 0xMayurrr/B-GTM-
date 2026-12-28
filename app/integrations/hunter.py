"""Hunter.io API v2 integration (domain email finder + email verifier).

Never logs or exposes `HUNTER_API_KEY`.
Conserves free-tier credits: only called when a website audit finds no public email,
or when explicitly verifying a candidate email address.
"""
from __future__ import annotations

import os
from typing import Any

import requests

BASE_URL = "https://api.hunter.io/v2"


def is_configured() -> bool:
    return bool(os.getenv("HUNTER_API_KEY", "").strip())


def check_auth(timeout: int = 12) -> tuple[bool, str]:
    key = os.getenv("HUNTER_API_KEY", "").strip()
    if not key:
        return False, "HUNTER_API_KEY missing"
    try:
        resp = requests.get(f"{BASE_URL}/account", params={"api_key": key}, timeout=timeout)
        if resp.status_code != 200:
            return False, f"Hunter API HTTP {resp.status_code}"
        data = (resp.json() or {}).get("data") or {}
        reqs = data.get("requests") or {}
        rem = (reqs.get("credits") or {}).get("remaining", "?")
        return True, f"Hunter connected ({data.get('plan_name', 'Free')}, {rem} credits remaining)"
    except Exception as exc:
        return False, f"Hunter error: {type(exc).__name__}"


def domain_search(domain: str, limit: int = 3, timeout: int = 15) -> tuple[list[dict[str, Any]], str]:
    """Find publicly indexed business emails for a domain via Hunter.io."""
    key = os.getenv("HUNTER_API_KEY", "").strip()
    dom = str(domain or "").strip().lower()
    if not key or not dom:
        return [], "missing_key_or_domain"
    try:
        resp = requests.get(
            f"{BASE_URL}/domain-search",
            params={"domain": dom, "limit": max(1, min(10, int(limit))), "api_key": key},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return [], f"hunter_http_{resp.status_code}"
        emails = ((resp.json() or {}).get("data") or {}).get("emails") or []
        out: list[dict[str, Any]] = []
        for e in emails:
            addr = str(e.get("value") or "").strip().lower()
            if not addr or "@" not in addr:
                continue
            sources = e.get("sources") or []
            src_url = str(sources[0].get("uri") or "") if sources and isinstance(sources[0], dict) else ""
            out.append(
                {
                    "email": addr,
                    "confidence": int(e.get("confidence") or 0),
                    "type": str(e.get("type") or ""),
                    "source_url": src_url or f"https://hunter.io/search/{dom}",
                }
            )
        out.sort(key=lambda x: x["confidence"], reverse=True)
        return out, ""
    except Exception as exc:
        return [], f"hunter_error:{type(exc).__name__}"


def verify_email(email: str, timeout: int = 15) -> dict[str, Any]:
    """Verify deliverability of a single email address via Hunter.io."""
    key = os.getenv("HUNTER_API_KEY", "").strip()
    addr = str(email or "").strip().lower()
    if not key or "@" not in addr:
        return {"ok": False, "status": "pending_no_provider", "error": "missing_key_or_email"}
    try:
        resp = requests.get(
            f"{BASE_URL}/email-verifier",
            params={"email": addr, "api_key": key},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return {"ok": False, "status": "error", "error": f"hunter_http_{resp.status_code}"}
        data = (resp.json() or {}).get("data") or {}
        raw_status = str(data.get("status") or "").lower()
        mapped = "valid" if raw_status in ("valid", "deliverable") else ("invalid" if raw_status in ("invalid", "undeliverable", "disposable") else "risky")
        return {
            "ok": True,
            "status": mapped,
            "raw_status": raw_status,
            "score": int(data.get("score") or 0),
        }
    except Exception as exc:
        return {"ok": False, "status": "error", "error": type(exc).__name__}
