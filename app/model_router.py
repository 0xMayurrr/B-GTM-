"""Central AI Model Router for ONEBOX GTM (free OpenCode model pool).

Note: placed at `app/model_router.py` (rather than `app/services/model_router.py`)
because `app/services.py` already exists as a module across the codebase.

Guarantees:
- Uses ONLY the verified free `opencode/*` models from `app/integrations/opencode.py`.
- Never silently switches to any paid provider/model.
- Never sends secrets or internal auth tokens.
- Bounded retries/fallbacks — no infinite loops, never breaks campaign execution.
- Persists non-secret metrics & agent assignments in SQLite `integration_settings`.
- Deterministic Python logic remains authoritative for DB, CRM, scoring, and tracking.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy.orm import Session

from .integrations import ai as ai_provider
from .integrations import opencode
from .services import log_activity, runtime_settings

ROUTER_CONFIG_KEY = "model_pool_config"
ROUTER_METRICS_KEY = "model_pool_metrics"

# All 7 ONEBOX agents and whether they benefit from LLM reasoning by default.
AGENT_SPECS: tuple[dict[str, Any], ...] = (
    {
        "agent": "market-researcher",
        "label": "Market Research Agent",
        "uses_llm": True,
        "default_model": "opencode/deepseek-v4.1-flash-free",
        "note": "Concise B2B target customer profile summary",
    },
    {
        "agent": "lead-discovery",
        "label": "Lead Discovery Agent",
        "uses_llm": False,
        "default_model": "opencode/mimo-v2.6-flash-free",
        "note": "Deterministic discovery (seeds/OSM/Places); optional query refinement note",
    },
    {
        "agent": "website-audit",
        "label": "Website Audit Agent",
        "uses_llm": True,
        "default_model": "opencode/hy4-flash-free",
        "note": "Deterministic HTML audit; optional concise AI summary of observed flags",
    },
    {
        "agent": "qualification",
        "label": "Lead Qualification Agent",
        "uses_llm": False,
        "default_model": "opencode/flint-v1.1-free",
        "note": "100% deterministic ICP scoring (threshold 80); LLM never approves leads",
    },
    {
        "agent": "outreach-personalisation",
        "label": "Outreach Personalisation Agent",
        "uses_llm": True,
        "default_model": "opencode/muse-ember-1.1-free",
        "note": "Grounded rewrite of approved template with strict URL/claim validation",
    },
    {
        "agent": "crm",
        "label": "CRM Agent",
        "uses_llm": False,
        "default_model": "opencode/nemotron-3.5-lightning-free",
        "note": "100% deterministic CSV / Google Sheets sync",
    },
    {
        "agent": "campaign-tracking",
        "label": "Campaign Tracking Agent",
        "uses_llm": False,
        "default_model": "opencode/iceman-free",
        "note": "100% deterministic webhook, suppression & auto-stop tracking",
    },
)

DEFAULT_ASSIGNMENTS: dict[str, str] = {a["agent"]: a["default_model"] for a in AGENT_SPECS}
DEFAULT_FALLBACK_ORDER: list[str] = list(opencode.FREE_MODEL_IDS)
MAX_FALLBACK_ATTEMPTS = 2


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_json_setting(db: Session, key: str, default: dict[str, Any]) -> dict[str, Any]:
    from .models import IntegrationSetting

    row = db.get(IntegrationSetting, key)
    if row and isinstance(row.config, dict):
        out = dict(default)
        out.update(row.config)
        return out
    return dict(default)


def _save_json_setting(db: Session, key: str, data: dict[str, Any]) -> None:
    from .models import IntegrationSetting

    row = db.get(IntegrationSetting, key)
    if row is None:
        db.add(IntegrationSetting(key=key, config=data))
    else:
        row.config = data
    db.commit()


def get_router_config(db: Session) -> dict[str, Any]:
    raw = _load_json_setting(
        db,
        ROUTER_CONFIG_KEY,
        {
            "assignments": dict(DEFAULT_ASSIGNMENTS),
            "fallback_order": list(DEFAULT_FALLBACK_ORDER),
            "max_attempts": MAX_FALLBACK_ATTEMPTS,
            "timeout_seconds": opencode.DEFAULT_TIMEOUT_SECONDS,
        },
    )
    assignments = dict(DEFAULT_ASSIGNMENTS)
    for agent, model in (raw.get("assignments") or {}).items():
        if agent in assignments and opencode.is_allowed_model(str(model)):
            assignments[agent] = str(model)

    fallback = [str(m) for m in (raw.get("fallback_order") or []) if opencode.is_allowed_model(str(m))]
    for m in opencode.FREE_MODEL_IDS:
        if m not in fallback:
            fallback.append(m)

    max_attempts = max(1, min(len(opencode.FREE_MODEL_IDS), int(raw.get("max_attempts", MAX_FALLBACK_ATTEMPTS) or MAX_FALLBACK_ATTEMPTS)))
    timeout = max(5, min(120, int(raw.get("timeout_seconds", opencode.DEFAULT_TIMEOUT_SECONDS) or opencode.DEFAULT_TIMEOUT_SECONDS)))
    return {
        "assignments": assignments,
        "fallback_order": fallback,
        "max_attempts": max_attempts,
        "timeout_seconds": timeout,
    }


def save_router_config(
    db: Session,
    assignments: dict[str, str] | None = None,
    fallback_order: list[str] | None = None,
    max_attempts: int | None = None,
    timeout_seconds: int | None = None,
) -> dict[str, Any]:
    cfg = get_router_config(db)
    if assignments is not None:
        for agent, model in assignments.items():
            if agent not in DEFAULT_ASSIGNMENTS:
                raise ValueError(f"Unknown agent: {agent}")
            if not opencode.is_allowed_model(model):
                raise ValueError(f"Model not in free OpenCode allowlist: {model}")
            cfg["assignments"][agent] = model
    if fallback_order is not None:
        cleaned: list[str] = []
        for m in fallback_order:
            if not opencode.is_allowed_model(m):
                raise ValueError(f"Model not in free OpenCode allowlist: {m}")
            if m not in cleaned:
                cleaned.append(m)
        for m in opencode.FREE_MODEL_IDS:
            if m not in cleaned:
                cleaned.append(m)
        cfg["fallback_order"] = cleaned
    if max_attempts is not None:
        cfg["max_attempts"] = max(1, min(len(opencode.FREE_MODEL_IDS), int(max_attempts)))
    if timeout_seconds is not None:
        cfg["timeout_seconds"] = max(5, min(120, int(timeout_seconds)))
    _save_json_setting(db, ROUTER_CONFIG_KEY, cfg)
    return cfg


def _empty_model_metric() -> dict[str, Any]:
    return {
        "requests": 0,
        "successes": 0,
        "failures": 0,
        "fallbacks_used": 0,
        "total_latency_ms": 0,
        "avg_latency_ms": 0,
        "available": None,  # None = untested, True/False from real calls
        "last_error": "",
        "last_used_at": "",
    }


def _load_metrics(db: Session) -> dict[str, Any]:
    raw = _load_json_setting(db, ROUTER_METRICS_KEY, {"models": {}, "totals": {"requests": 0, "successes": 0, "failures": 0, "fallbacks_used": 0}, "active_model": ""})
    models_map = raw.get("models") if isinstance(raw.get("models"), dict) else {}
    for mid in opencode.FREE_MODEL_IDS:
        if mid not in models_map or not isinstance(models_map[mid], dict):
            models_map[mid] = _empty_model_metric()
        else:
            for k, v in _empty_model_metric().items():
                models_map[mid].setdefault(k, v)
    raw["models"] = models_map
    raw.setdefault("totals", {"requests": 0, "successes": 0, "failures": 0, "fallbacks_used": 0})
    raw.setdefault("active_model", "")
    return raw


def _record_outcome(db: Session, model_id: str, ok: bool, latency_ms: int, error: str = "", was_fallback: bool = False) -> None:
    metrics = _load_metrics(db)
    entry = metrics["models"].setdefault(model_id, _empty_model_metric())
    entry["requests"] = int(entry.get("requests", 0)) + 1
    entry["total_latency_ms"] = int(entry.get("total_latency_ms", 0)) + max(0, int(latency_ms))
    entry["avg_latency_ms"] = int(entry["total_latency_ms"] / max(1, entry["requests"]))
    entry["last_used_at"] = _now_iso()
    metrics["totals"]["requests"] = int(metrics["totals"].get("requests", 0)) + 1

    if ok:
        entry["successes"] = int(entry.get("successes", 0)) + 1
        entry["available"] = True
        entry["last_error"] = ""
        metrics["totals"]["successes"] = int(metrics["totals"].get("successes", 0)) + 1
        metrics["active_model"] = model_id
        if was_fallback:
            entry["fallbacks_used"] = int(entry.get("fallbacks_used", 0)) + 1
            metrics["totals"]["fallbacks_used"] = int(metrics["totals"].get("fallbacks_used", 0)) + 1
    else:
        entry["failures"] = int(entry.get("failures", 0)) + 1
        entry["available"] = False
        entry["last_error"] = str(error or "")[:160]
        metrics["totals"]["failures"] = int(metrics["totals"].get("failures", 0)) + 1

    _save_json_setting(db, ROUTER_METRICS_KEY, metrics)


def candidate_chain(db: Session, agent_name: str) -> list[str]:
    cfg = get_router_config(db)
    primary = cfg["assignments"].get(agent_name) or opencode.FREE_MODEL_IDS[0]
    ordered = [primary]
    for m in cfg["fallback_order"]:
        if m not in ordered:
            ordered.append(m)
    return ordered[: cfg["max_attempts"]]


def generate_for_agent(
    db: Session,
    agent_name: str,
    prompt: str,
    system: str = "You are a precise B2B research assistant. Never invent facts, contacts, results, or claims.",
    validator: Callable[[str], bool] | None = None,
    campaign_id: str = "",
) -> dict[str, Any]:
    """Route an agent prompt through the configured provider or free OpenCode pool.

    Always returns a dict: `{"text": str|None, "model": str, "used_fallback": bool, "provider": str, "attempts": [...]}`.
    On total failure returns `text=None` so callers fall back cleanly to deterministic Python logic.
    """
    settings = runtime_settings(db)
    provider = str(settings.get("ai_provider") or "none").lower()

    if provider == "none":
        return {"text": None, "model": "", "used_fallback": False, "provider": "none", "attempts": []}

    if provider in ("openai-compatible", "gemini"):
        text = ai_provider.generate(
            prompt,
            system=system,
            provider=provider,
            model=str(settings.get("ai_model") or ""),
            base_url=str(settings.get("ai_base_url") or ""),
            temperature=float(settings.get("ai_temperature", 0.2)),
        )
        if text and (validator is None or validator(text)):
            return {"text": text, "model": str(settings.get("ai_model") or provider), "used_fallback": False, "provider": provider, "attempts": []}
        return {"text": None, "model": "", "used_fallback": False, "provider": provider, "attempts": []}

    if provider != "opencode":
        return {"text": None, "model": "", "used_fallback": False, "provider": provider, "attempts": []}

    cfg = get_router_config(db)
    chain = candidate_chain(db, agent_name)
    attempts: list[dict[str, Any]] = []
    for idx, model_id in enumerate(chain):
        was_fallback = idx > 0
        res = opencode.generate_with_meta(
            prompt=prompt,
            model_id=model_id,
            system=system,
            timeout=cfg["timeout_seconds"],
        )
        if res["ok"] and res["text"]:
            if validator is not None and not validator(res["text"]):
                err = "validation_rejected"
                _record_outcome(db, model_id, False, res["latency_ms"], error=err, was_fallback=was_fallback)
                attempts.append({"model": model_id, "ok": False, "error": err, "latency_ms": res["latency_ms"]})
                continue
            _record_outcome(db, model_id, True, res["latency_ms"], was_fallback=was_fallback)
            attempts.append({"model": model_id, "ok": True, "error": "", "latency_ms": res["latency_ms"]})
            if was_fallback and campaign_id:
                log_activity(db, campaign_id, "info", f"Model router ({agent_name}) fell back to {model_id} after {idx} failure(s).")
            return {
                "text": res["text"],
                "model": model_id,
                "used_fallback": was_fallback,
                "provider": "opencode",
                "attempts": attempts,
            }
        err = res.get("error") or "unknown_error"
        _record_outcome(db, model_id, False, res["latency_ms"], error=err, was_fallback=was_fallback)
        attempts.append({"model": model_id, "ok": False, "error": err, "latency_ms": res["latency_ms"]})

    if campaign_id:
        log_activity(db, campaign_id, "warning", f"Model router ({agent_name}): all {len(attempts)} free OpenCode model(s) failed; using deterministic fallback.")
    return {"text": None, "model": "", "used_fallback": True, "provider": "opencode", "attempts": attempts}


def probe_model(db: Session, model_id: str, timeout: int = 35) -> dict[str, Any]:
    """Run a tiny real connectivity check against a single allowlisted free model."""
    if not opencode.is_allowed_model(model_id):
        raise ValueError(f"Model not in free OpenCode allowlist: {model_id}")
    res = opencode.generate_with_meta(
        prompt="Reply with exactly: OK",
        model_id=model_id,
        system="You are a connectivity test. Output only OK.",
        timeout=timeout,
    )
    _record_outcome(db, model_id, res["ok"], res["latency_ms"], error=res.get("error", ""))
    return {
        "model": model_id,
        "ok": res["ok"],
        "latency_ms": res["latency_ms"],
        "error": res.get("error", ""),
        "transport": res.get("transport", ""),
        "sample": (res["text"] or "")[:80],
    }


def get_pool_snapshot(db: Session) -> dict[str, Any]:
    """Return non-secret dashboard payload for the AI Model Pool section."""
    cfg = get_router_config(db)
    metrics = _load_metrics(db)
    status = opencode.check_status()
    models_out: list[dict[str, Any]] = []
    for meta in opencode.FREE_MODELS:
        mid = meta["id"]
        m = metrics["models"].get(mid, _empty_model_metric())
        models_out.append(
            {
                **meta,
                "requests": m.get("requests", 0),
                "successes": m.get("successes", 0),
                "failures": m.get("failures", 0),
                "fallbacks_used": m.get("fallbacks_used", 0),
                "avg_latency_ms": m.get("avg_latency_ms", 0),
                "available": m.get("available"),
                "last_error": m.get("last_error", ""),
                "last_used_at": m.get("last_used_at", ""),
            }
        )
    agents_out = [
        {
            **spec,
            "assigned_model": cfg["assignments"].get(spec["agent"], spec["default_model"]),
        }
        for spec in AGENT_SPECS
    ]
    return {
        "provider_status": status,
        "active_model": metrics.get("active_model", ""),
        "totals": metrics.get("totals", {}),
        "models": models_out,
        "agents": agents_out,
        "fallback_order": cfg["fallback_order"],
        "max_attempts": cfg["max_attempts"],
        "timeout_seconds": cfg["timeout_seconds"],
    }
