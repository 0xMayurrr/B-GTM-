"""Configurable AI model provider for research and personalisation.

Returns None when no provider is configured so callers use deterministic,
evidence-only fallbacks. Prompts and responses are logged only as metadata.
"""
from __future__ import annotations

import os
from typing import Any

import requests


def generate(
    prompt: str,
    system: str = "You are a precise B2B research assistant. Never invent facts, contacts, results, or claims.",
    provider: str = "none",
    model: str = "",
    base_url: str = "",
    temperature: float = 0.2,
) -> str | None:
    provider = (provider or "none").lower()
    if provider == "opencode":
        from . import opencode

        return opencode.generate(prompt, model_id=model or "", system=system)
    if provider == "gemini":
        key = os.getenv("GOOGLE_API_KEY", "").strip()
        if not key:
            return None
        chosen = model or "gemini-2.5-flash-lite"
        try:
            resp = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{chosen}:generateContent",
                params={"key": key},
                json={
                    "systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": temperature},
                },
                timeout=25,
            )
            if resp.status_code != 200:
                return None
            data = resp.json()
            parts = (((data.get("candidates") or [{}])[0]).get("content") or {}).get("parts") or []
            text = "\n".join(str(p.get("text", "")) for p in parts if p.get("text")).strip()
            return text or None
        except Exception:
            return None
    if provider == "openai-compatible":
        key = os.getenv("OPENAI_API_KEY", "").strip()
        if not key or not base_url:
            return None
        try:
            endpoint = base_url.rstrip("/") + "/chat/completions"
            resp = requests.post(
                endpoint,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "model": model or "gpt-4o-mini",
                    "temperature": temperature,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": prompt},
                    ],
                },
                timeout=25,
            )
            if resp.status_code != 200:
                return None
            data = resp.json()
            return (data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip() or None
        except Exception:
            return None
    return None
