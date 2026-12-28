"""Unit tests for the free OpenCode model pool and central model router."""
from __future__ import annotations

import atexit
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

_TMP_DIR = tempfile.mkdtemp(prefix="onebox-router-test-")
os.environ["ONEBOX_DATABASE_URL"] = "sqlite:///" + str(Path(_TMP_DIR) / "router_test.db")
os.environ["ONEBOX_CRM_DIR"] = str(Path(_TMP_DIR) / "crm")
Path(os.environ["ONEBOX_CRM_DIR"]).mkdir(parents=True, exist_ok=True)
os.environ["ONEBOX_SESSION_SECRET"] = "test-session-secret-not-for-production"
os.environ["ONEBOX_ADMIN_PASSWORD"] = "test-admin-password"

from fastapi.testclient import TestClient  # noqa: E402

from app.auth import create_token  # noqa: E402
from app.db import SessionLocal, engine as _test_engine, init_db  # noqa: E402
from app.integrations import opencode  # noqa: E402
from app.main import app  # noqa: E402
from app.model_router import (  # noqa: E402
    generate_for_agent,
    get_pool_snapshot,
    get_router_config,
    save_router_config,
)
from app.services import save_settings  # noqa: E402

atexit.register(lambda: (_test_engine.dispose(), __import__("shutil").rmtree(_TMP_DIR, ignore_errors=True)))


class ModelRouterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.client = TestClient(app)
        cls.headers = {"Authorization": "Bearer " + create_token("admin")}

    def setUp(self):
        with SessionLocal() as db:
            save_settings(db, {"ai_provider": "opencode", "mode": "mock"})
            save_router_config(
                db,
                assignments={"market-researcher": "opencode/deepseek-v4.1-flash-free"},
                fallback_order=[
                    "opencode/deepseek-v4.1-flash-free",
                    "opencode/mimo-v2.6-flash-free",
                    "opencode/hy4-flash-free",
                ],
                max_attempts=3,
                timeout_seconds=15,
            )

    def test_free_allowlist_blocks_paid_models(self):
        self.assertEqual(len(opencode.FREE_MODEL_IDS), 9)
        self.assertTrue(opencode.is_allowed_model("opencode/deepseek-v4.1-flash-free"))
        self.assertFalse(opencode.is_allowed_model("anthropic/claude-sonnet-4-6"))
        self.assertFalse(opencode.is_allowed_model("openai/gpt-4o"))
        res = opencode.generate_with_meta("hi", "anthropic/claude-sonnet-4-6")
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "disallowed_or_paid_model")
        self.assertEqual(res["transport"], "blocked")

    def test_fallback_on_failure_and_metrics(self):
        calls = []

        def fake_call(prompt, model_id, system="", timeout=45):
            calls.append(model_id)
            if model_id == "opencode/deepseek-v4.1-flash-free":
                return {"ok": False, "model": model_id, "text": None, "latency_ms": 120, "error": "rate_limit", "transport": "cli"}
            return {"ok": True, "model": model_id, "text": "Concise verified summary", "latency_ms": 250, "error": "", "transport": "cli"}

        with SessionLocal() as db, patch("app.integrations.opencode.generate_with_meta", side_effect=fake_call):
            out = generate_for_agent(db, "market-researcher", "test prompt")
            self.assertEqual(out["text"], "Concise verified summary")
            self.assertEqual(out["model"], "opencode/mimo-v2.6-flash-free")
            self.assertTrue(out["used_fallback"])
            self.assertEqual(calls, ["opencode/deepseek-v4.1-flash-free", "opencode/mimo-v2.6-flash-free"])
            snap = get_pool_snapshot(db)
            self.assertEqual(snap["active_model"], "opencode/mimo-v2.6-flash-free")
            self.assertGreaterEqual(snap["totals"]["fallbacks_used"], 1)

    def test_validator_rejection_triggers_fallback(self):
        def fake_call(prompt, model_id, system="", timeout=45):
            if model_id == "opencode/deepseek-v4.1-flash-free":
                return {"ok": True, "model": model_id, "text": "We guarantee 100% results!", "latency_ms": 100, "error": "", "transport": "cli"}
            return {"ok": True, "model": model_id, "text": "Grounded text with Reply STOP.", "latency_ms": 180, "error": "", "transport": "cli"}

        with SessionLocal() as db, patch("app.integrations.opencode.generate_with_meta", side_effect=fake_call):
            out = generate_for_agent(
                db,
                "market-researcher",
                "test prompt",
                validator=lambda t: "guarantee" not in t.lower() and "reply stop" in t.lower(),
            )
            self.assertEqual(out["model"], "opencode/mimo-v2.6-flash-free")
            self.assertTrue(out["used_fallback"])

    def test_all_models_fail_returns_deterministic_none(self):
        def always_fail(prompt, model_id, system="", timeout=45):
            return {"ok": False, "model": model_id, "text": None, "latency_ms": 50, "error": "timeout", "transport": "cli"}

        with SessionLocal() as db, patch("app.integrations.opencode.generate_with_meta", side_effect=always_fail):
            out = generate_for_agent(db, "market-researcher", "test prompt")
            self.assertIsNone(out["text"])
            self.assertEqual(len(out["attempts"]), 3)

    def test_pool_api_auth_validation_and_no_secrets(self):
        self.assertEqual(self.client.get("/api/models/pool").status_code, 401)
        r = self.client.get("/api/models/pool", headers=self.headers)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(len(body["models"]), 9)
        raw_text = str(body).lower()
        self.assertNotIn("opencode_server_password", raw_text)
        self.assertNotIn("api_key", raw_text)

        bad = self.client.put(
            "/api/models/pool",
            headers=self.headers,
            json={"assignments": {"market-researcher": "anthropic/claude-opus-4-6"}},
        )
        self.assertEqual(bad.status_code, 422)

        ok = self.client.put(
            "/api/models/pool",
            headers=self.headers,
            json={"assignments": {"outreach-personalisation": "opencode/hy4-flash-free"}},
        )
        self.assertEqual(ok.status_code, 200)
        with SessionLocal() as db:
            self.assertEqual(get_router_config(db)["assignments"]["outreach-personalisation"], "opencode/hy4-flash-free")


if __name__ == "__main__":
    unittest.main(verbosity=2)
