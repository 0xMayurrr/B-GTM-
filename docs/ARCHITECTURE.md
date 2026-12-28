# Architecture & Agent Workflow

## Components

```
static/                Vanilla JS single-page dashboard (no npm build step)
app/main.py            FastAPI REST API + webhook receiver + static hosting
app/auth.py            Admin token auth (HMAC-signed, role-based)
app/db.py, models.py   SQLite/SQLAlchemy persistent store
app/services.py        State, metrics, approval checks, safety gates, queue helpers
app/orchestrator.py    Job dispatch + lifecycle transitions
app/worker.py          Independent background worker (python -m app.worker)
app/agents/            7 modular agents
app/integrations/      Places, Sheets, Instantly, AI provider, status
scripts/               Existing audited research/audit/qualify/approval scripts (reused)
config/                Human-locked policy, packages, ICP, CRM schema, approval lock
data/onebox_gtm.db     Persistent SQLite database (gitignored)
```

The runtime does **not** depend on an interactive OpenCode session. It uses installed Python packages and calls configured model APIs directly.

## Database schema (`data/onebox_gtm.db`)

| Table | Purpose |
|---|---|
| `campaigns` | Persistent campaign settings, status, mode, approval reference, limits |
| `leads` | One row per deduplicated business; research notes, audit findings, ICP evidence, outreach/reply state |
| `contacts` | Contact-level email, consent basis, verification status |
| `email_events` | Idempotent event log: `draft_created`, `sent`, `mock_sends` (payload.mock), `imported_to_instantly`, `replied`, `bounced`, `opt_out`, `complaint`, `meeting_booked`, `auth_failure` |
| `jobs` | Durable job queue with idempotency keys, attempts, backoff, run_after scheduling |
| `approvals` | Cached validation results for signed human approval records |
| `suppression` | Permanent do-not-contact ledger (email or domain) |
| `integration_settings` | Non-secret runtime settings + connection status |
| `activity_events` | Dashboard activity feed |
| `webhook_events` | Deduplicated inbound provider events |

## Agent workflow (triggered on Start Campaign)

1. **Market Research Agent** (`app/agents/market_research.py`) — builds a target profile from editable campaign region/niches and optional configured AI model. No invented statistics.
2. **Lead Discovery Agent** (`lead_discovery.py`) — uses Google Places API (New) Text Search (respecting attribution and storage rules; no LinkedIn scraping) or imports the previously researched real Dubai real-estate pool in mock mode. Deduplicates by domain.
3. **Website Audit Agent** (`website_audit.py`) — calls `scripts/audit_site.audit_one` on public homepages and linked contact/about pages; records observed flags, socials, phones, and public emails with source URLs.
4. **Qualification Agent** (`qualification.py`) — checks suppression and duplicate emails, then calls `scripts/qualify.score_prospect` for an evidence-based 0–100 ICP score and explanation; queues personalisation for scores ≥ 80 with published contact evidence.
5. **Outreach Personalisation Agent** (`outreach_personalisation.py`) — uses approved templates (or truthful default draft templates) plus observed audit facts; optional AI rewrite is accepted only if it introduces no new URLs, banned claims, or placeholders. Drafts include `[POSTAL ADDRESS]` and a plain-text opt-out line.
6. **CRM Agent** (`crm.py`) — deduplicated sync to local CSV CRM (`data/crm/`) and optionally Google Sheets when credentials exist.
7. **Campaign Tracking Agent** (`campaign_tracking.py`) — processes Instantly webhook events, stops all channels on reply/opt-out, maintains suppression, triggers auto-stop thresholds, and schedules follow-ups on policy days `[4, 9]`.

## Job queue & retry safety

- The worker polls `jobs` where `status = pending` and `run_after <= now`, atomically claims one job (`status = running`), runs it, and records `done`, `pending` (retry with backoff or waiting for human verification), `skipped`, or `failed`.
- Idempotency keys on both `jobs` and `email_events` prevent duplicate sends after worker restarts.
- Stale `running` jobs locked for >10 minutes are recovered to `pending` on worker startup.
- `qualify` jobs defer themselves while `audit` jobs are still pending for the campaign.
- Human updates to lead eligibility/verification/consent (`PATCH /api/leads/{id}`) enqueue any waiting send step.

## Outreach safety model (fail closed)

- Policy values in `config/campaign-policy.json` are human-locked and hash-checked in `config/approval-lock.json` (`scripts/approval_controller.py --verify-lock`). API rejects `daily_limit > 20` and any mode/permission escalation by AI.
- `evaluate_send_gate()` checks every condition immediately before any send/import: emergency stop, campaign running, auto-stop thresholds, daily limit, ICP ≥ 80, published email + source evidence, human eligibility approval, email verification, human-confirmed lawful basis, suppression, no reply/opt-out, and step idempotency.
- In live mode additionally requires a valid HMAC-SHA256 signed approval record with matching campaign/scope/limits, approved audience/templates/sending account, `approved_instantly_campaign_id`, and `INSTANTLY_API_KEY`.
- `instantly_client.add_leads_to_campaign` only imports leads; it never activates an Instantly campaign. Activation remains a separate human action.
- Webhook ingestion (`POST /api/webhooks/instantly`) requires `X-OneBox-Webhook-Token` and is fail-closed when unset.

## Enriching buying signals

`data/prospects/signals.csv` is an empty header-only file for human-verified buying signals (`prospect_id,website,signal_type,evidence,source_url,date_observed`). `scripts/qualify.py` and the Qualification Agent use it when present; signals are never fabricated.
