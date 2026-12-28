# AGENTS.md — BUILDICY · ONEBOX International GTM Operating System

This file is the operating manual for every OpenCode agent working in this project. Read it before acting.

## 1. Mission

Build and operate a predictable international client acquisition engine for **BUILDICY / ONEBOX**.

- **First objective:** acquire the first **5 paying international ONEBOX clients**.
- **First market:** UAE — **Dubai**.
- **First industry:** **Real estate** — real estate agencies, boutique property brokerages, independent firms, luxury property agencies, property management companies.
- **Expansion after Dubai validation:** Australia, United Kingdom, United States (do not start until Dubai is validated and a human approves).

## 2. Locked commercial facts

**ONEBOX packages (do not change without explicit human approval):**

| Package | Setup (USD) | Monthly (USD) |
|---|---|---|
| Starter | $399 | $149 |
| Growth | $699 | $199 |
| Pro | $1,999 | $299 |

**ONEBOX services (from master brief):** website development, social media management, short-form video and reels, SEO, digital presence management, related digital growth services.

**Unconfirmed — flag before commercial proposals:**
- Exact deliverables/inclusions per package (Starter/Growth/Pro) are **not defined** in the brief. Do not invent them.
- Whether AI automation / WhatsApp chatbots are part of ONEBOX packages (present in legacy docs, not in the new brief).
- Sender identity and postal address for compliance footers.
- Case studies, testimonials, client results, guarantees — **none are verified**. Never invent them.

**Verified proof already on record (from `.agents/product-marketing.md`):** portfolio.buildicy.com — 6 live client sites (KindredWear, RS Technologies, VibeStay, K Ramen, Ghost Noodle, Dharani Dates), 7 real client Reels, 4 managed IG pages. No public revenue/lead metrics.

## 3. Non-negotiable rules

1. **Never fabricate** prospects, companies, contacts, emails, statistics, case studies, testimonials, results, or guarantees.
2. **Never guess email addresses.** Record only publicly available business contact information with the source URL.
3. **Separate verified facts from assumptions.** Every research claim needs a source URL and access date.
4. **Never send email/messages** unless a human-approved campaign record exists and the sending controller validates it.
5. **Never modify** `config/campaign-policy.json`, `config/packages.json`, `config/icp.json`, or `campaigns/approved/**` without explicit human instruction. AI may not change its own permissions, sending limits, or prices.
6. **Never contact suppressed/opted-out recipients.** Stop all channels immediately on opt-out or reply.
7. **Do not scrape** websites or platforms in violation of their terms. Public homepage fetches for audit are allowed; no LinkedIn scraping; respect Google Maps Platform storage/attribution rules.
8. **Do not assume an integration is connected** because a config file exists. Verify credentials and connections; mark missing integrations as PENDING.
9. **Preserve existing work.** Do not delete or overwrite existing files without reading them first. Legacy home-services docs in `.agents/` are historical — do not use them for the real-estate campaign.
10. **Keep an execution log** in `logs/execution.log` for meaningful actions.

## 4. Directory map

```
onebox marketing/
├── AGENTS.md                      # this file
├── opencode.jsonc                 # OpenCode project config (model, skills path, Context7 MCP)
├── .env.example                   # required env vars (no secrets)
├── .agents/                       # product marketing context + legacy docs (preserved)
├── .claude/skills/                # official marketing skills (coreyhaines31/marketingskills)
├── .opencode/agents/              # 7 specialized subagents
├── config/
│   ├── packages.json              # locked ONEBOX prices + unconfirmed inclusions
│   ├── icp.json                   # ICP scoring rubric + segments
│   ├── campaign-policy.json       # sending/automation policy (human-controlled)
│   ├── crm-schema.json            # Google Sheets / local CRM schema
│   └── approval-lock.json         # hashes of protected policy files
├── data/
│   ├── prospects/                 # prospect master CSV/JSON + discovery sources
│   ├── research/                  # market research, segments, ICP, competitors
│   ├── audits/                    # per-domain digital audit JSON
│   └── crm/                       # local CSV CRM (8 tabs) — works without Google credentials
├── campaigns/
│   ├── drafts/                    # outreach drafts (not approved, not sent)
│   ├── approved/                  # signed human approval records ONLY (protected)
│   └── sent/                      # send logs (empty until approved sending)
├── scripts/                       # maintainable Python automation
├── app/                           # ONEBOX GTM FastAPI backend, 7 agents, integrations, worker
├── static/                        # ONEBOX GTM dashboard UI (HTML/CSS/JS)
├── tests/                         # mock-mode workflow tests (unittest)
├── docs/                          # ARCHITECTURE.md, API.md, DEPLOYMENT.md
├── README.md                      # setup and operation guide
├── reports/                       # inventory, setup, research, shortlist, readiness reports
└── logs/                          # execution.log
```

**ONEBOX GTM runtime (independent of OpenCode CLI):**
- `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` — dashboard + REST API
- `python -m app.worker` — persistent background campaign worker
- `python -m unittest discover -s tests -v` — mock-mode test suite
- Live sending remains disabled until `mode=live`, valid HMAC-signed human approval, credentials, lawful basis, and Instantly activation.

## 5. Agent roster

Invoke via the Task tool (`subagent_type` = agent name). All are subagents; the main agent coordinates and reconciles conflicts.

| Agent | File | Responsibility | Writes to |
|---|---|---|---|
| `market-researcher` | `.opencode/agents/market-researcher.md` | Markets, niches, demand, buyer personas, buying signals, segments | `data/research/`, `reports/` |
| `competitor-analyst` | `.opencode/agents/competitor-analyst.md` | Competing agencies, positioning, public pricing, gaps, differentiation | `data/research/`, `reports/` |
| `lead-hunter` | `.opencode/agents/lead-hunter.md` | Discover real businesses, websites, public contacts, source URLs, dedupe | `data/prospects/` |
| `lead-qualifier` | `.opencode/agents/lead-qualifier.md` | Verify info, ICP fit, 0–100 score, prioritize | `data/prospects/`, `data/crm/` |
| `digital-auditor` | `.opencode/agents/digital-auditor.md` | Website/mobile/SEO/social/branding/conversion audit | `data/audits/` |
| `outreach-specialist` | `.opencode/agents/outreach-specialist.md` | Personalized cold emails, LinkedIn notes, follow-ups, package fit | `campaigns/drafts/` |
| `sales-strategist` | `.opencode/agents/sales-strategist.md` | Discovery scripts, requirements, proposals, objections, pipeline | `campaigns/drafts/`, `reports/` |

**Agent limits:** no agent may launch campaigns, send messages, change prices/policy, approve audiences/templates, or modify `campaigns/approved/**`.

## 6. Marketing skills

Installed in `.claude/skills/` from `coreyhaines31/marketingskills` (official). Load with the `skill` tool when the task matches.

Core for this project: `product-marketing`, `customer-research`, `prospecting`, `cold-email`, `competitor-profiling`, `competitors`, `offers`, `pricing`, `sales-enablement`, `revops`, `marketing-plan`, `copywriting`, `seo-audit`, `social`, `analytics`.

Note: the brief's `comp-profile` maps to official `competitor-profiling`; `sales-enable` maps to `sales-enablement`.

## 7. ICP scoring (0–100)

| Criterion | Max points |
|---|---|
| Industry fit (Dubai real estate segment) | 25 |
| Website improvement opportunity | 20 |
| Social media opportunity | 20 |
| Business activity | 15 |
| Verified contact availability | 10 |
| Buying signals | 10 |

**Outreach threshold:** ICP score ≥ 80, verified business contact, source evidence, suppression check, contact eligibility check, email verification, and a valid human-approved campaign record.

## 8. Automation policy

**Allowed automatically:** market/competitor research, prospect discovery, data verification, dedupe, qualification, digital audits, CRM updates, outreach draft generation, reporting, approved follow-up scheduling.

**Requires explicit initial human approval:** launching a campaign, approving an audience, approving message templates, authorizing a sending account, setting sending limits, changing offer/pricing, expanding to another market.

**Initial policy limits (see `config/campaign-policy.json`):** daily sending limit 20; min ICP 80; verified contact required; source evidence required; suppression check required; contact eligibility check required; email verification required; campaign approval required; AI cannot modify sending limits or prices.

**Approval protection:** approval records are HMAC-SHA256 signed with a human-held `APPROVAL_SIGNING_KEY`; the sending controller validates signature, expiry, scope, policy, suppression, eligibility, and verification immediately before any send. Fail closed.

## 9. Scripts (run from project root)

| Script | Purpose | Credentials |
|---|---|---|
| `python scripts/check_env.py` | Show integration/credential status (no secrets printed) | None |
| `python scripts/audit_site.py --input data/prospects/prospects.csv` | Fetch public homepages and produce digital audit JSON/CSV | None |
| `python scripts/qualify.py` | Compute ICP scores from audit + prospect data | None |
| `python scripts/crm_store.py ...` | Local CSV CRM operations (add/dedupe/stage/report) | None |
| `python scripts/places_discover.py --query "real estate agency in Dubai"` | Google Places API (New) discovery | `GOOGLE_MAPS_API_KEY` |
| `python scripts/sheets_crm.py --check` / `--create` / `--sync` | Google Sheets CRM | Google credentials |
| `python scripts/instantly_client.py --check` | Instantly API v2 auth/status | `INSTANTLY_API_KEY` |
| `python scripts/approval_controller.py --validate <record>` | Validate signed campaign approval | `APPROVAL_SIGNING_KEY` |
| `python scripts/sending_controller.py --campaign <id> --dry-run` | Pre-send gate (dry-run only until approved) | Instantly + approval key |
| `python scripts/report.py` | Daily/weekly report from CRM data | None |

## 10. Current status

- **Phase 1:** complete — `reports/project-inventory.md`.
- **Phase 2:** complete — `opencode.jsonc`, Context7 MCP, model verified.
- **Phase 3:** skills validated; `competitors` installed.
- **Phase 4:** 7 agents created.
- **Phase 5–8:** scripts/config built; Google Maps, Google Sheets, Instantly credentials **PENDING**.
- **Phase 9–13:** Mission 001 executed — see `reports/` and `data/`.
- **ONEBOX GTM runtime built:** FastAPI dashboard + SQLite (`data/onebox_gtm.db`) + worker + 7 agent classes + integrations + `static/` UI + mock-mode test suite (`tests/test_workflow.py`, 4 passing) + docs (`README.md`, `docs/`). Run: `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` and `python -m app.worker`.
- **Discovery pool:** 100 Dubai real-estate seeds (`scripts/seed_prospects.py`), 49 verified public websites in `data/prospects/prospects.csv`; buying signals require human-verified entries in `data/prospects/signals.csv`.
- **Real mock run:** 49 leads, 41 audited, top ICP score 72, 0 qualified, 0 drafts, campaign `mission-001` stopped, `emails_sent=0`, `mock_sends=0`.
- **No emails have been sent. No campaign is approved.**

## 11. Commands / workflow

1. `python scripts/check_env.py` — verify what is connected.
2. Research → `data/research/`; prospects → `data/prospects/`; audits → `data/audits/`.
3. Qualify → `data/prospects/qualified.csv`; shortlist → `reports/shortlist-top25.md`.
4. Drafts → `campaigns/drafts/`; human reviews and signs approval record → `campaigns/approved/`.
5. Only then may `sending_controller.py` import approved leads to Instantly / send within limits.

## 12. Changelog

- 2026-12-26 — Project operating manual created; new master brief (Dubai real estate, locked package prices) supersedes legacy home-services wave 1 docs, which are preserved as historical.
- 2026-12-26 — ONEBOX GTM runtime built (FastAPI + SQLite + worker + 7 agents + static dashboard + integrations + tests + docs); 100-prospect seed pool with 49 verified websites; real mock pipeline executed (0 qualified, 0 sends).
