"""OpenCode free-model provider integration.

Connects to OpenCode through a supported interface:
1. Authenticated headless server (`opencode serve`) when `OPENCODE_SERVER_URL` is set
   (HTTP Basic auth via `OPENCODE_SERVER_USERNAME` / `OPENCODE_SERVER_PASSWORD`).
2. Local authenticated OpenCode CLI (`opencode run -m <model> --pure --format json`)
   when no server URL is configured.

Security & cost guarantees:
- Strictly allowlists ONLY the discovered free `opencode/*` model IDs.
- Never silently falls back to any paid provider (e.g., `anthropic/*`).
- Never exposes credentials, tokens, or auth headers to callers or the frontend.
- Fails closed to `None` on timeout, rate-limit, auth, or transport errors.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from typing import Any

import requests

# Exact free model IDs returned by `opencode models` on this machine (9 total).
# Note: paid `anthropic/*` models are intentionally excluded.
FREE_MODELS: tuple[dict[str, str], ...] = (
    {
        "id": "opencode/deepseek-v4.1-flash-free",
        "label": "DeepSeek V4.1 Flash (Free)",
        "tier": "primary",
        "strength": "Balanced B2B research, structured summaries, concise rewriting",
    },
    {
        "id": "opencode/mimo-v2.6-flash-free",
        "label": "MiMo V2.6 Flash (Free)",
        "tier": "primary",
        "strength": "Fast structured extraction and short-form copywriting",
    },
    {
        "id": "opencode/hy4-flash-free",
        "label": "HY4 Flash (Free)",
        "tier": "primary",
        "strength": "General fast reasoning and summarization",
    },
    {
        "id": "opencode/flint-v1.1-free",
        "label": "Flint V1.1 (Free)",
        "tier": "secondary",
        "strength": "Alternative reasoning and audit commentary",
    },
    {
        "id": "opencode/muse-ember-1.1-free",
        "label": "Muse Ember 1.1 (Free)",
        "tier": "secondary",
        "strength": "Natural tone outreach rewriting",
    },
    {
        "id": "opencode/big-pickle",
        "label": "Big Pickle (Free)",
        "tier": "secondary",
        "strength": "General-purpose fallback reasoning",
    },
    {
        "id": "opencode/iceman-free",
        "label": "Iceman (Free)",
        "tier": "fallback",
        "strength": "Lightweight fallback generation",
    },
    {
        "id": "opencode/nemotron-3.5-lightning-free",
        "label": "Nemotron 3.5 Lightning (Free)",
        "tier": "fallback",
        "strength": "Low-latency fallback classification/summaries",
    },
    {
        "id": "opencode/nemotron-3.5-super-vl-free",
        "label": "Nemotron 3.5 Super VL (Free)",
        "tier": "fallback",
        "strength": "High-capacity fallback reasoning",
    },
)

FREE_MODEL_IDS: tuple[str, ...] = tuple(m["id"] for m in FREE_MODELS)
FREE_MODEL_SET: frozenset[str] = frozenset(FREE_MODEL_IDS)

DEFAULT_TIMEOUT_SECONDS = int(os.getenv("OPENCODE_TIMEOUT_SECONDS", "30") or "30")


def is_allowed_model(model_id: str) -> bool:
    """Strictly reject any model not in the verified free OpenCode allowlist."""
    return str(model_id or "").strip() in FREE_MODEL_SET


def list_free_models() -> list[dict[str, str]]:
    return [dict(m) for m in FREE_MODELS]


def _server_config() -> tuple[str, tuple[str, str] | None]:
    url = os.getenv("OPENCODE_SERVER_URL", "").strip().rstrip("/")
    password = os.getenv("OPENCODE_SERVER_PASSWORD", "").strip()
    username = os.getenv("OPENCODE_SERVER_USERNAME", "opencode").strip() or "opencode"
    auth = (username, password) if password else None
    return url, auth


def _cli_path() -> str | None:
    return shutil.which("opencode") or shutil.which("opencode.cmd")


def transport_mode() -> str:
    url, _ = _server_config()
    if url:
        return "server"
    if _cli_path():
        return "cli"
    return "unavailable"


def check_status() -> dict[str, Any]:
    """Non-secret availability report for Settings UI and health checks."""
    url, auth = _server_config()
    cli = _cli_path()
    server_ok = False
    server_note = ""
    if url:
        try:
            resp = requests.get(f"{url}/global/health", auth=auth, timeout=5)
            server_ok = resp.status_code == 200
            server_note = "Headless server reachable" if server_ok else f"Server HTTP {resp.status_code}"
        except Exception as exc:
            server_note = f"Server unreachable: {type(exc).__name__}"
    connected = server_ok or bool(cli)
    return {
        "connected": connected,
        "transport": "server" if server_ok else ("cli" if cli else "unavailable"),
        "server_configured": bool(url),
        "server_reachable": server_ok,
        "server_note": server_note,
        "cli_available": bool(cli),
        "free_models_count": len(FREE_MODELS),
    }


def _extract_server_text(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    parts = payload.get("parts") or []
    chunks: list[str] = []
    for p in parts:
        if isinstance(p, dict) and p.get("type") == "text" and p.get("text"):
            chunks.append(str(p["text"]))
    return "\n".join(chunks).strip()


def _extract_cli_text(raw_stdout: str) -> str:
    """Parse OpenCode `--format json` JSONL output, with safe plain-text fallback."""
    chunks: list[str] = []
    saw_json = False
    for line in (raw_stdout or "").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("{") and s.endswith("}"):
            try:
                evt = json.loads(s)
                saw_json = True
            except Exception:
                continue
            part = evt.get("part") if isinstance(evt, dict) else None
            if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                chunks.append(str(part["text"]))
            elif isinstance(evt, dict) and evt.get("type") == "text":
                val = evt.get("text") or evt.get("content")
                if val:
                    chunks.append(str(val))
    if chunks:
        return "\n".join(chunks).strip()
    if saw_json:
        return ""
    return (raw_stdout or "").strip()


def _classify_error(message: str) -> str:
    low = (message or "").lower()
    if any(k in low for k in ("429", "rate limit", "too many requests", "quota")):
        return "rate_limit"
    if any(k in low for k in ("timeout", "timed out")):
        return "timeout"
    if any(k in low for k in ("401", "403", "unauthorized", "auth")):
        return "auth_error"
    if any(k in low for k in ("unable to connect", "econnrefused", "connection", "unreachable", "network")):
        return "unavailable"
    return "provider_error"


def _call_server(
    model_id: str,
    full_prompt: str,
    timeout: int,
) -> tuple[str | None, str]:
    url, auth = _server_config()
    if not url:
        return None, "server_not_configured"
    if "/" not in model_id:
        return None, "invalid_model_id"
    provider_id, inner_model_id = model_id.split("/", 1)
    session_id = ""
    try:
        sess = requests.post(
            f"{url}/session",
            json={"title": "onebox-gtm-task"},
            auth=auth,
            timeout=min(10, timeout),
        )
        if sess.status_code not in (200, 201):
            return None, f"{_classify_error(sess.text)}:session_http_{sess.status_code}"
        session_id = str((sess.json() or {}).get("id") or "")
        if not session_id:
            return None, "invalid_output:missing_session_id"

        resp = requests.post(
            f"{url}/session/{session_id}/message",
            json={
                "model": {"providerID": provider_id, "modelID": inner_model_id},
                "parts": [{"type": "text", "text": full_prompt}],
            },
            auth=auth,
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None, f"{_classify_error(resp.text)}:message_http_{resp.status_code}"
        text = _extract_server_text(resp.json())
        if not text:
            return None, "invalid_output:empty_response"
        return text, ""
    except requests.Timeout:
        return None, "timeout"
    except requests.RequestException as exc:
        return None, f"{_classify_error(str(exc))}:{type(exc).__name__}"
    finally:
        if session_id:
            try:
                requests.delete(f"{url}/session/{session_id}", auth=auth, timeout=5)
            except Exception:
                pass


def _call_cli(
    model_id: str,
    full_prompt: str,
    timeout: int,
) -> tuple[str | None, str]:
    cli = _cli_path()
    if not cli:
        return None, "unavailable:opencode_cli_not_found"
    cmd = [
        cli,
        "run",
        "-m",
        model_id,
        "--pure",
        "--format",
        "json",
        full_prompt,
    ]
    try:
        # Run in an isolated temp dir with stdin=DEVNULL so project-level MCP
        # servers (e.g. context7 in opencode.jsonc) do not stall headless calls.
        proc = subprocess.Popen(
            cmd,
            cwd=tempfile.gettempdir(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    check=False,
                )
            else:
                proc.kill()
            return None, "timeout"
        returncode = proc.returncode
    except OSError as exc:
        return None, f"unavailable:{type(exc).__name__}"

    if returncode != 0:
        err_text = (stderr or stdout or "")[:300]
        return None, f"{_classify_error(err_text)}:exit_{returncode}"

    text = _extract_cli_text(stdout or "")
    if not text:
        return None, "invalid_output:empty_response"
    return text, ""


def generate_with_meta(
    prompt: str,
    model_id: str,
    system: str = "You are a precise B2B research assistant. Never invent facts, contacts, results, or claims.",
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Execute one bounded call against an allowlisted free OpenCode model."""
    chosen = str(model_id or "").strip()
    if not is_allowed_model(chosen):
        return {
            "ok": False,
            "model": chosen,
            "text": None,
            "latency_ms": 0,
            "error": "disallowed_or_paid_model",
            "transport": "blocked",
        }

    full_prompt = f"{system.strip()}\n\n{prompt.strip()}" if system else prompt.strip()
    t0 = time.monotonic()
    url, _ = _server_config()
    if url:
        text, err = _call_server(chosen, full_prompt, timeout)
        transport = "server"
    else:
        text, err = _call_cli(chosen, full_prompt, timeout)
        transport = "cli"
    latency_ms = int((time.monotonic() - t0) * 1000)
    return {
        "ok": bool(text),
        "model": chosen,
        "text": text,
        "latency_ms": latency_ms,
        "error": err,
        "transport": transport,
    }


def generate(
    prompt: str,
    model_id: str = "",
    system: str = "You are a precise B2B research assistant. Never invent facts, contacts, results, or claims.",
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> str | None:
    chosen = model_id.strip() if model_id else FREE_MODEL_IDS[0]
    res = generate_with_meta(prompt, chosen, system=system, timeout=timeout)
    return res["text"] if res["ok"] else None
