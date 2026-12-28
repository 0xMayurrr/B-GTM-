#!/usr/bin/env python3
"""Campaign approval controller for BUILDICY / ONEBOX.

Approval records must be signed with HMAC-SHA256 using a human-held
APPROVAL_SIGNING_KEY. AI agents must never hold or generate the key.

The sending controller calls validate_approval() immediately before any send
and fails closed on any missing/invalid check.

Examples:
    python scripts/approval_controller.py --check-key
    python scripts/approval_controller.py --validate campaigns/approved/<id>.json
    APPROVAL_SIGNING_KEY=... python scripts/approval_controller.py --sign record.json --out signed.json
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import (  # noqa: E402
    APPROVAL_LOCK_PATH,
    CONFIG_DIR,
    PROJECT_ROOT,
    load_config,
    load_env,
    read_json,
    today,
)

PROTECTED_FILES = [
    "config/campaign-policy.json",
    "config/packages.json",
    "config/icp.json",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_lock() -> dict[str, Any]:
    files = {}
    for rel in PROTECTED_FILES:
        p = PROJECT_ROOT / rel
        files[rel] = {"sha256": sha256_file(p) if p.exists() else None, "locked": True}
    return {"version": 1, "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "files": files}


def verify_lock() -> list[str]:
    errors: list[str] = []
    lock = read_json(APPROVAL_LOCK_PATH, default=None)
    if not lock:
        return ["approval-lock.json is missing (protected config hashes not verified)"]
    for rel in PROTECTED_FILES:
        expected = (lock.get("files", {}).get(rel) or {}).get("sha256")
        p = PROJECT_ROOT / rel
        if not p.exists():
            errors.append(f"Protected file missing: {rel}")
            continue
        actual = sha256_file(p)
        if expected != actual:
            errors.append(f"Protected file modified since lock: {rel}")
    return errors


def canonical_json(record: dict[str, Any]) -> str:
    payload = {k: v for k, v in record.items() if k != "signature"}
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_signature(record: dict[str, Any], key: str) -> str:
    return hmac.new(key.encode("utf-8"), canonical_json(record).encode("utf-8"), hashlib.sha256).hexdigest()


def sign_record(record: dict[str, Any], key: str) -> dict[str, Any]:
    signed = dict(record)
    signed.pop("signature", None)
    signed["signature_algorithm"] = "HMAC-SHA256"
    signed["signature"] = compute_signature(signed, key)
    return signed


def _parse_date(value: str) -> datetime | None:
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _parse_iso(value: str) -> datetime | None:
    try:
        v = str(value).replace("Z", "+00:00")
        dt = datetime.fromisoformat(v)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def validate_approval(record_or_path: dict[str, Any] | str | Path, policy: dict[str, Any] | None = None, check_lock: bool = True) -> tuple[bool, list[str], dict[str, Any]]:
    """Validate a campaign approval record. Returns (valid, errors, record)."""
    errors: list[str] = []
    if isinstance(record_or_path, (str, Path)):
        record = read_json(record_or_path, default=None)
        if record is None:
            return False, [f"Approval record not found or invalid JSON: {record_or_path}"], {}
    else:
        record = record_or_path
    if not isinstance(record, dict):
        return False, ["Approval record must be a JSON object"], {}

    if policy is None:
        policy = load_config("campaign-policy.json") or {}
    if check_lock:
        errors.extend(verify_lock())

    approval_cfg = policy.get("approval", {})
    required_fields = approval_cfg.get("required_fields", [])
    for field in required_fields:
        if field not in record or record.get(field) in (None, "", [], {}):
            errors.append(f"Missing required field: {field}")

    # Signature verification (fail closed if no key)
    key = os.getenv("APPROVAL_SIGNING_KEY", "")
    if not key:
        errors.append("APPROVAL_SIGNING_KEY is not set — cannot verify approval signature")
    else:
        signature = record.get("signature", "")
        if not signature:
            errors.append("Missing signature")
        else:
            expected = compute_signature(record, key)
            if not hmac.compare_digest(str(signature), expected):
                errors.append("Invalid signature (record was modified or signed with a different key)")

    # Expiry and timestamp
    expiry = _parse_date(record.get("expiry_date", ""))
    now = datetime.now(timezone.utc)
    if not expiry:
        errors.append("Invalid or missing expiry_date (expected YYYY-MM-DD)")
    elif expiry < now:
        errors.append(f"Approval expired on {record.get('expiry_date')}")
    approval_ts = _parse_iso(record.get("approval_timestamp", ""))
    if not approval_ts:
        errors.append("Invalid or missing approval_timestamp (expected ISO-8601)")
    elif approval_ts > now.replace(second=0, microsecond=0):
        # Allow small clock skew of 1 day
        if (approval_ts - now).total_seconds() > 86400:
            errors.append("approval_timestamp is in the future")

    # Scope checks
    scope = policy.get("scope", {})
    market = str(record.get("market", "")).upper()
    if "UAE" not in market and "DUBAI" not in market:
        errors.append(f"Market '{record.get('market')}' is outside approved policy scope ({scope.get('market')})")
    industry = str(record.get("industry", "")).lower()
    if "real estate" not in industry:
        errors.append(f"Industry '{record.get('industry')}' is outside approved policy scope ({scope.get('industry')})")

    # Limit checks
    limits = policy.get("limits", {})
    policy_daily = int(limits.get("daily_sending_limit", 20))
    try:
        daily = int(record.get("daily_sending_limit", 0))
        if daily <= 0 or daily > policy_daily:
            errors.append(f"daily_sending_limit must be 1..{policy_daily} (got {record.get('daily_sending_limit')})")
    except Exception:
        errors.append("daily_sending_limit must be an integer")
    follow = record.get("follow_up_limits")
    if not isinstance(follow, dict):
        errors.append("follow_up_limits must be an object (e.g. max_emails_per_prospect, max_follow_ups)")
    else:
        try:
            if int(follow.get("max_emails_per_prospect", 99)) > int(limits.get("max_emails_per_prospect", 3)):
                errors.append("follow_up_limits.max_emails_per_prospect exceeds policy")
            if int(follow.get("max_follow_ups", 99)) > int(limits.get("max_follow_ups", 2)):
                errors.append("follow_up_limits.max_follow_ups exceeds policy")
        except Exception:
            errors.append("follow_up_limits values must be integers")

    # Required approvals
    for field in ("approved_audience", "approved_email_templates", "approved_sending_account"):
        val = record.get(field)
        if isinstance(val, (list, dict)) and len(val) == 0:
            errors.append(f"{field} is empty")
    if str(record.get("compliance_review_status", "")).lower() not in ("approved", "pass", "passed"):
        errors.append("compliance_review_status must be 'approved'")

    return len(errors) == 0, errors, record


def main() -> int:
    load_env()
    parser = argparse.ArgumentParser(description="Campaign approval controller")
    parser.add_argument("--check-key", action="store_true", help="Check if APPROVAL_SIGNING_KEY is set")
    parser.add_argument("--validate", help="Validate a signed approval record JSON")
    parser.add_argument("--sign", help="Sign an approval record JSON (HUMAN ONLY — requires APPROVAL_SIGNING_KEY)")
    parser.add_argument("--out", help="Output path for --sign")
    parser.add_argument("--verify-lock", action="store_true", help="Verify protected config hashes")
    parser.add_argument("--show-lock", action="store_true", help="Print protected config hashes")
    args = parser.parse_args()

    if args.check_key:
        print("APPROVAL_SIGNING_KEY: " + ("SET" if os.getenv("APPROVAL_SIGNING_KEY", "").strip() else "MISSING (pending human setup)"))
        return 0
    if args.verify_lock:
        errs = verify_lock()
        if errs:
            print("LOCK CHECK FAILED:")
            for e in errs:
                print("  -", e)
            return 1
        print("Protected config hashes match approval-lock.json.")
        return 0
    if args.show_lock:
        lock = compute_lock()
        print(json.dumps(lock, indent=2))
        return 0
    if args.validate:
        valid, errors, record = validate_approval(args.validate)
        print(f"Approval validation: {'VALID' if valid else 'INVALID'}")
        if record:
            print(f"  campaign_id: {record.get('campaign_id', '?')}")
            print(f"  market: {record.get('market', '?')} | industry: {record.get('industry', '?')}")
            print(f"  expiry_date: {record.get('expiry_date', '?')}")
        for e in errors:
            print("  -", e)
        return 0 if valid else 1
    if args.sign:
        key = os.getenv("APPROVAL_SIGNING_KEY", "").strip()
        if not key:
            print("ERROR: APPROVAL_SIGNING_KEY is not set. Human must set it in the environment to sign.")
            return 2
        record = read_json(args.sign, default=None)
        if not isinstance(record, dict):
            print(f"ERROR: could not read JSON object from {args.sign}")
            return 2
        signed = sign_record(record, key)
        out = args.out or args.sign.replace(".json", ".signed.json")
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(signed, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        print(f"Signed approval record written to {out}")
        print("Reminder: signing is a human approval action. Verify scope, audience, templates, and compliance first.")
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
