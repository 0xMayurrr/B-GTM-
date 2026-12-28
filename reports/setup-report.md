# BUILDICY / ONEBOX — Setup & Readiness Report

_Last updated: 2026-12-26 (UTC)_

## Summary

The BUILDICY / ONEBOX international GTM operating system is configured in `onebox marketing/` for the first market (**Dubai, UAE — Real Estate**). All local automation runs without credentials. External integrations (Google Maps, Google Sheets, Instantly, email verification, approval signing key) are **PENDING human credentials** and clearly marked.

No emails have been sent. No campaign is approved.

## Environment (verified)

| Component | Status |
|---|---|
| Working directory | `C:\Users\KARTHICK MAYUR\OneDrive\Pictures\buildicy\onebox marketing` |
| OpenCode | v1.18.2 installed; model `opencode/deepseek-v4.1-flash-free` active |
| Python | 3.13.7 (requests, lxml, pandas, openpyxl, googleapiclient, google.auth, dotenv OK) |
| Node | v22.12.0 |
| Local CSV CRM | AVAILABLE (`data/crm/`, 8 tabs initialized) |
| Google Places API | PENDING — `GOOGLE_MAPS_API_KEY` missing |
| Google Sheets CRM | PENDING — credentials + spreadsheet ID missing |
| Instantly API v2 | PENDING — `INSTANTLY_API_KEY` missing (API contract verified from official docs) |
| Approval signing key | PENDING — `APPROVAL_SIGNING_KEY` missing (human-held) |
| Email verification | PENDING — no provider key (`HUNTER_API_KEY` missing) |
| Web research tools | AVAILABLE (websearch/webfetch) |

## Delivered

### 1. Project operating manual
- `AGENTS.md` — mission, locked commercial facts, 10 non-negotiable rules, directory map, agent roster, integration policy, script map, workflow.
- `opencode.jsonc` — model, instructions, skills path, Context7 MCP.
- `.env.example` — required env vars (no secrets).
- `.gitignore` — protects `.env`, credentials, raw data, logs, `campaigns/approved/**`.
- `config/approval-lock.json` — SHA-256 hashes of protected config files (verified passing).

### 2. Config (human-controlled)
- `config/packages.json` — locked prices: Starter $399/$149, Growth $699/$199, Pro $1,999/$299; package inclusions marked UNCONFIRMED.
- `config/icp.json` — 0–100 scoring rubric (industry 25, website 20, social 20, business activity 15, verified contact 10, buying signals 10) + qualification requirements.
- `config/campaign-policy.json` — daily limit 20, min ICP 80, all checks required, AI permission flags false, HMAC-SHA256 approval required, compliance rules (opt-out, suppression, no tracking, bounce/complaint stop).
- `config/crm-schema.json` — 8 tabs: Prospects, Qualified, Outreach, Replies, Meetings, Clients, Suppression, Reports.

### 3. Marketing skills (19 official skills from `coreyhaines31/marketingskills`)
`analytics, cold-email, competitor-profiling, competitors, content-strategy, copywriting, cro, customer-research, emails, marketing-ideas, marketing-plan, offers, pricing, product-marketing, prospecting, revops, sales-enablement, seo-audit, social`

Brief mappings: `comp-profile` → `competitor-profiling`; `sales-enable` → `sales-enablement`.

### 4. Subagents (7 in `.opencode/agents/`)
`market-researcher`, `competitor-analyst`, `lead-hunter`, `lead-qualifier`, `digital-auditor`, `outreach-specialist`, `sales-strategist` — each has explicit write scope and prohibitions (no sending, no approval, no policy/price changes, no fabrication).

### 5. Scripts (11, all compile clean)
| Script | Purpose | Credentials |
|---|---|---|
| `scripts/common.py` | Shared paths/env/logging/CSV/JSON helpers | None |
| `scripts/check_env.py` | Integration/credential status (no secret values printed) | None |
| `scripts/crm_store.py` | Local CSV CRM: init, sync-prospects, sync-tab, update-stage, suppress, check, stats | None |
| `scripts/places_discover.py` | Google Places API (New) discovery | `GOOGLE_MAPS_API_KEY` |
| `scripts/audit_site.py` | Public homepage audit (status, HTTPS, mobile, SEO, social links, contact routes, booking) | None |
| `scripts/qualify.py` | Evidence-based ICP scoring → qualified/rejected + report | None |
| `scripts/sheets_crm.py` | Google Sheets CRM (`--check`, `--create`, `--sync`) | Google creds |
| `scripts/instantly_client.py` | Instantly API v2 checks/read + approved lead import helper (never activates) | `INSTANTLY_API_KEY` |
| `scripts/approval_controller.py` | HMAC-SHA256 signing (human) + strict validation + config lock check | `APPROVAL_SIGNING_KEY` |
| `scripts/sending_controller.py` | Fail-closed pre-send gate (dry-run default; `--execute` only imports to approved Instantly campaign) | Instantly + approval key |
| `scripts/report.py` | Daily/weekly pipeline report from local CRM | None |

### 6. Smoke tests (run from project root)
- `python scripts/check_env.py` — all config/files/dirs OK; external creds PENDING.
- `python scripts/approval_controller.py --verify-lock` — protected config hashes match.
- `python scripts/approval_controller.py --check-key` — `APPROVAL_SIGNING_KEY: MISSING (pending human setup)`.
- `python scripts/crm_store.py init` — 8 local CRM tabs created in `data/crm/`.
- `python scripts/instantly_client.py --check` — fails closed with `PENDING` message.
- `python scripts/sending_controller.py --campaign mission-001 --dry-run` — `BLOCKED: no signed approval record found`; no leads eligible; no messages sent.

### 7. Approval record template
- `campaigns/drafts/approval-record-template.json` — unsigned; human fills audience, templates, sender, compliance status, expiry, then signs with `scripts/approval_controller.py --sign`.

## Pending — human actions required

1. **Credentials** — add to `.env`: `GOOGLE_MAPS_API_KEY`, Google Sheets credentials + `GOOGLE_SHEETS_SPREADSHEET_ID`, `INSTANTLY_API_KEY`, `HUNTER_API_KEY` (or chosen verifier), and human-held `APPROVAL_SIGNING_KEY`.
2. **Package inclusions** — confirm exact Starter/Growth/Pro deliverables and whether AI automation/WhatsApp chatbots are included. Do not publish or email inclusions until confirmed.
3. **Compliance footer facts** — confirm sender identity and postal address for `hello@buildicy.com`.
4. **Sending domain & deliverability** — confirm secondary sending domain/account, SPF/DKIM/DMARC, open/click tracking disabled, warm-up status.
5. **Campaign approval** — review shortlist, drafts, and compliance report, then sign the approval record.

## Guarantees enforced in code
- No signed approval → `sending_controller.py` blocks; dry-run makes no changes.
- Approval validation checks HMAC signature, expiry, scope (UAE + Real Estate), daily/follow-up limits within policy, non-empty audience/templates/sender, compliance status approved, and protected-config hashes.
- Per-lead gate checks ICP ≥ 80, verified email + source URL, source evidence, suppression (local list + tab), contact eligibility, email verification status, duplicates, and daily limit.
- AI agents cannot modify `campaign-policy.json`, `packages.json`, `icp.json`, `approval-lock.json`, or `campaigns/approved/**`.
- `instantly_client.py` never activates campaigns or sends messages on its own.
