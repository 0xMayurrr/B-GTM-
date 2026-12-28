"""Free, unlimited DNS/MX email-domain verifier (zero API keys, zero credits).

Uses only Python stdlib (`socket`, `subprocess` calling system `nslookup`) so it
never costs credits and catches invalid/non-mail domains automatically.
"""
from __future__ import annotations

import re
import socket
import subprocess
from typing import Any

EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")
DISPOSABLE_DOMAINS = frozenset({
    "example.com", "test.com", "sentry.io", "mailinator.com", "tempmail.com",
    "guerrillamail.com", "10minutemail.com", "yopmail.com", "trashmail.com",
})


def check_email_domain(email: str, timeout: int = 6) -> dict[str, Any]:
    """Validate email syntax and verify domain accepts mail (MX or A record fallback)."""
    addr = str(email or "").strip().lower()
    if not EMAIL_RE.match(addr):
        return {"ok": True, "status": "invalid", "reason": "bad_syntax"}
    domain = addr.rsplit("@", 1)[1]
    if domain in DISPOSABLE_DOMAINS:
        return {"ok": True, "status": "invalid", "reason": "disposable_or_placeholder"}

    # 1. Try DNS MX lookup via system nslookup (zero pip dependencies).
    try:
        proc = subprocess.run(
            ["nslookup", "-type=mx", domain],
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        out = (proc.stdout or "").lower()
        if "mail exchanger" in out or "mx preference" in out:
            return {"ok": True, "status": "valid_mx", "reason": "mx_record_found"}
        if "non-existent domain" in out or "nxdomain" in out or "can't find" in out:
            return {"ok": True, "status": "invalid", "reason": "domain_not_found"}
    except Exception:
        pass

    # 2. Fallback: basic DNS A/AAAA resolution.
    try:
        socket.getaddrinfo(domain, None)
        return {"ok": True, "status": "valid_domain", "reason": "domain_resolves"}
    except socket.gaierror:
        return {"ok": True, "status": "invalid", "reason": "dns_unresolved"}
    except Exception:
        return {"ok": False, "status": "unknown", "reason": "lookup_unavailable"}
