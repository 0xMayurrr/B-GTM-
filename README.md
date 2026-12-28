# ONEBOX GTM — BUILDICY

AI-powered client acquisition dashboard and persistent campaign worker for **ONEBOX by BUILDICY**.

- **Default mode: MOCK** — discovery, website audits, ICP scoring, and email drafting run on real researched data; **no live emails are ever sent unless a human signs an approval record and enables live mode.**
- Region and industry are editable in the UI; nothing about the market or niche is hardcoded.
- Initially configured example campaign: **Dubai, UAE · Real Estate Agencies · ONEBOX by BUILDICY** (`buildicy.com`, `hello@buildicy.com`).

## Requirements

- Python 3.11+ with: `fastapi`, `uvicorn`, `sqlalchemy`, `pydantic`, `requests`, `lxml`, `python-dotenv`, `httpx` (for tests), `google-generativeai` (optional AI provider).
- On Windows this project was built and tested with Python 3.13.7 and FastAPI 0.116 / SQLAlchemy 2.0.

## Quick start

```powershell
# 1. Copy environment template and (optionally) add credentials
Copy-Item .env.example .env

# 2. Start the backend API + dashboard UI
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 3. In a second terminal, start the persistent background worker
python -m app.worker
```

Open <http://127.0.0.1:8000>.

**Admin login:** set `ONEBOX_ADMIN_PASSWORD` in `.env`. If unset, a random local password is generated once and printed to the console and `data/admin-bootstrap.txt` (gitignored). Delete that file after saving the password.

The API continues running campaigns even when the browser tab or OpenCode CLI is closed, as long as the worker process is deployed and running.

## Using the dashboard

1. **Settings** — review integration connection statuses and required credentials; keep mode on `Mock` until approvals and credentials are ready.
2. **Campaigns** — edit the example campaign (`mission-001`) or create a new one: region, country, city, niches, ICP criteria, ONEBOX package, daily limit (capped by locked policy), approved templates, and lawful basis for contact.
3. Click **Start**. The worker queues discovery → website audit → qualification → personalisation → send gate → CRM sync.
4. **Leads** — search/filter leads, inspect research notes, audit findings, ICP evidence, and drafts. Human admins can mark contact eligibility, email verification status, and lawful basis.
5. **Dashboard** — real database metrics, pipeline chart, queue status, and recent activity.
6. **EMERGENCY STOP** — immediately stops all campaigns and skips queued jobs; requires a human admin to clear.

## Mock vs live mode

| | Mock mode (default) | Live mode |
|---|---|---|
| Discovery | Imports previously researched real Dubai real-estate prospects from `data/prospects/prospects.csv` when region/industry match; otherwise requires `GOOGLE_MAPS_API_KEY` | Google Places API (New) + compliant web research |
| Website audits | Real public homepage/contact-page fetches | Same |
| Email drafts | Truthful templates + optional configured AI provider | Same, from approved templates only |
| Sending | Records `mock_sent` events (`payload.mock = true`); **no email transmitted** | Fail-closed gate + import of eligible leads into an approved Instantly campaign (human activates sending in Instantly) |
| Approval | Not required for mock drafts | HMAC-signed human approval record mandatory |

**No email is sent during development or testing.** Live sending requires all of the following:

- `APPROVAL_SIGNING_KEY` configured;
- a signed approval record at `campaigns/approved/{campaign_id}.json`, validated by `scripts/approval_controller.py` (signature, expiry, scope, limits, config lock, compliance status, approved audience/templates/sending account);
- `INSTANTLY_API_KEY`, `approved_instantly_campaign_id`, and an authorised sending account;
- human-confirmed lawful basis for every contact (a public email address alone is **not** consent);
- local suppression check clear, contact eligibility and email verification approved, ICP ≥ 80, bounce/complaint thresholds not exceeded, no reply/opt-out, and no active emergency stop.

To sign an approval record (human only):

```powershell
python scripts/approval_controller.py --sign campaigns/drafts/approval-record-template.json --out campaigns/approved/mission-001.json
python scripts/approval_controller.py --validate campaigns/approved/mission-001.json
```

## Required credentials (all currently PENDING)

| Integration | Environment variables |
|---|---|
| Google Maps / Places API (New) | `GOOGLE_MAPS_API_KEY` |
| Google Sheets CRM | `GOOGLE_SERVICE_ACCOUNT_FILE` or `GOOGLE_OAUTH_CLIENT_FILE` + `GOOGLE_OAUTH_TOKEN_FILE` |
| Instantly API v2 | `INSTANTLY_API_KEY`, `ONEBOX_WEBHOOK_TOKEN` |
| Campaign approval signing | `APPROVAL_SIGNING_KEY` |
| Email verification | `HUNTER_API_KEY` |
| Optional AI provider | `OPENAI_API_KEY` + `OPENAI_BASE_URL`, or `GOOGLE_API_KEY` |

Missing integrations show `PENDING` in Settings. No secrets are displayed in plaintext anywhere in the UI, logs, or API responses.

## Tests and verification

```powershell
python -m compileall -q app scripts
python -m unittest discover -s tests -v
python scripts/check_env.py
python scripts/approval_controller.py --verify-lock
python scripts/approval_controller.py --check-key
```

Tests run against a temporary SQLite database and isolated CRM directory in **mock mode only**; they never send messages or modify protected configs.

## Documentation

- [Architecture & agent workflow](docs/ARCHITECTURE.md)
- [REST API reference](docs/API.md)
- [Deployment & production setup](docs/DEPLOYMENT.md)
- Project operating manual: [AGENTS.md](AGENTS.md)
