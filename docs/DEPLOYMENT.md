# Deployment & Production Setup

## Local / single-server deployment (Windows)

1. Copy `.env.example` to `.env`, set `ONEBOX_ADMIN_PASSWORD`, `ONEBOX_SESSION_SECRET`, and `APPROVAL_SIGNING_KEY` (generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`). Keep `.env` outside version control.
2. Install dependencies (see README).
3. Run the API with a production ASGI server bound to localhost behind HTTPS:
   ```powershell
   python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
4. Run the worker as a separate long-lived process so campaigns survive browser/CLI closure:
   ```powershell
   python -m app.worker
   ```
   For unattended operation, register both as Windows Services (e.g. NSSM or Task Scheduler "Run whether user is logged on or not" with restart-on-failure), or run on a small Linux VPS with `systemd`.
5. Put a TLS reverse proxy (Caddy/Nginx/IIS) in front of port 8000 and restrict admin access to known IPs. Set HSTS at the proxy.

## Linux systemd example

```ini
[Unit]
Description=ONEBOX GTM API
After=network.target

[Service]
WorkingDirectory=/opt/onebox-gtm
EnvironmentFile=/opt/onebox-gtm/.env
ExecStart=/opt/onebox-gtm/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=always
User=onebox

[Install]
WantedBy=multi-user.target
```

```ini
[Unit]
Description=ONEBOX GTM Worker
After=network.target

[Service]
WorkingDirectory=/opt/onebox-gtm
EnvironmentFile=/opt/onebox-gtm/.env
ExecStart=/opt/onebox-gtm/.venv/bin/python -m app.worker
Restart=always
User=onebox

[Install]
WantedBy=multi-user.target
```

## SQLite vs PostgreSQL

The default store is `data/onebox_gtm.db` (WAL mode, busy timeout). For multi-worker deployment, set `ONEBOX_DATABASE_URL=postgresql+psycopg://...` and install `psycopg[binary]`; SQLAlchemy models are dialect-neutral. Job claiming uses `with_for_update(skip_locked=True)` for concurrent workers.

## Credentials required before live mode

- `GOOGLE_MAPS_API_KEY` — Google Maps Platform (New) Text Search, with billing and Places API enabled.
- `GOOGLE_SERVICE_ACCOUNT_FILE` (or OAuth client + token) — Google Sheets API access to the shared ONEBOX CRM workbook.
- `INSTANTLY_API_KEY` — Instantly API v2; `ONEBOX_WEBHOOK_TOKEN` for inbound events.
- `APPROVAL_SIGNING_KEY` — human-held HMAC key for signing campaign approvals.
- `HUNTER_API_KEY` (or equivalent) — email verification before send.
- Optional `OPENAI_API_KEY`/`OPENAI_BASE_URL` or `GOOGLE_API_KEY` for AI-assisted personalisation.

## Human approval checklist before enabling live sending

1. Verify `python scripts/approval_controller.py --verify-lock` and `--check-key`.
2. Confirm sender identity, domain authentication (SPF/DKIM/DMARC), and postal address for compliance footers.
3. Confirm a lawful basis for each recipient; publicly visible email addresses are **not** consent. Check UAE PDPL and recipient-country marketing/privacy laws.
4. Review and approve target audience, message templates, and sending limits (≤ 20/day, min ICP 80).
5. Sign the campaign approval record with `APPROVAL_SIGNING_KEY` via `scripts/approval_controller.py --sign` and validate it.
6. Set mode to `Live` in Settings and start the campaign. Instantly campaign activation remains a separate human action.

## Operations

- Back up `data/onebox_gtm.db` (SQLite backup API or filesystem copy while WAL is checkpointed) and `data/crm/` regularly.
- Monitor `/api/health`, `/api/dashboard` → `queue.failed`, and `logs/execution.log`.
- Auto-stop triggers: bounce rate > 2%, ≥ 1 complaint, or Instantly auth failure. The global EMERGENCY STOP button halts all campaigns and jobs immediately.
- Never commit `.env`, database files, or approval signing keys.
