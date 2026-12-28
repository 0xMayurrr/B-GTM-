"""Dashboard authentication and role-based access control."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

from fastapi import Depends, HTTPException, Request, status

from .config import data_path


def _secret() -> str:
    configured = os.getenv("ONEBOX_SESSION_SECRET", "").strip()
    if configured:
        return configured
    secret_file = data_path("data") / ".session-secret"
    secret_file.parent.mkdir(parents=True, exist_ok=True)
    if not secret_file.exists():
        secret_file.write_text(secrets.token_urlsafe(48), encoding="utf-8")
        try:
            os.chmod(secret_file, 0o600)
        except OSError:
            pass
    return secret_file.read_text(encoding="utf-8").strip()


def _admin_password() -> str:
    configured = os.getenv("ONEBOX_ADMIN_PASSWORD", "").strip()
    if configured:
        return configured
    bootstrap = data_path("data") / "admin-bootstrap.txt"
    bootstrap.parent.mkdir(parents=True, exist_ok=True)
    if not bootstrap.exists():
        generated = secrets.token_urlsafe(18)
        bootstrap.write_text(
            "ONEBOX GTM local admin password (generated once; delete this file after saving)\n"
            f"ONEBOX_ADMIN_PASSWORD={generated}\n",
            encoding="utf-8",
        )
        try:
            os.chmod(bootstrap, 0o600)
        except OSError:
            pass
        print(f"[ONEBOX GTM] Local admin password created at {bootstrap}", flush=True)
    for line in bootstrap.read_text(encoding="utf-8").splitlines():
        if line.startswith("ONEBOX_ADMIN_PASSWORD="):
            return line.split("=", 1)[1].strip()
    return ""


def verify_password(password: str) -> bool:
    expected = _admin_password()
    if not expected:
        return False
    return hmac.compare_digest(password, expected)


def create_token(role: str = "admin", ttl_hours: int = 12) -> str:
    payload = {"role": role, "exp": int(time.time()) + ttl_hours * 3600, "nonce": secrets.token_hex(8)}
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(_secret().encode(), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def decode_token(token: str) -> dict[str, Any] | None:
    try:
        raw, sig = token.rsplit(".", 1)
        expected = hmac.new(_secret().encode(), raw.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        pad = "=" * (-len(raw) % 4)
        payload = json.loads(base64.urlsafe_b64decode(raw + pad))
        if int(payload.get("exp", 0)) < time.time():
            return None
        if payload.get("role") not in ("admin", "viewer"):
            return None
        return payload
    except Exception:
        return None


def _token_from_request(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.headers.get("x-onebox-token", "").strip()


def get_role(request: Request) -> str:
    payload = decode_token(_token_from_request(request))
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    return str(payload["role"])


def require_admin(role: str = Depends(get_role)) -> str:
    if role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return role
