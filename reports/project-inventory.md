# BUILDICY – ONEBOX International GTM Operating System
## Phase 1 – Project Inventory Report

**Date:** 2026-12-26
**Working directory:** `C:\Users\KARTHICK MAYUR\OneDrive\Pictures\buildicy\onebox marketing`
**Inspected by:** OpenCode (GTM Architect / Marketing Ops Engineer)
**Rule applied:** Inspect first, preserve useful work, do not overwrite or delete existing files.

---

## 1. Existing project files (preserved)

| Path | Type | Status | Notes |
|---|---|---|---|
| `.agents/product-marketing.md` | Product marketing context v2 | Preserved, will be updated with changelog | Confirmed ONEBOX intl / ORU BOX India split, UAE wave 1, portfolio proof, open questions |
| `.agents/onebox-international-acquisition.md` | Acquisition system draft | Preserved (historical) | Previous direction: home services, US/UK/UAE priority |
| `.agents/onebox-wave1-uae.md` | UAE home-services wave 1 plan | Preserved (historical) | Previous niche: UAE home services; 18 seed companies; prices "quote per deal" |
| `.agents/onebox-wave1-first10-drafts.md` | First 10 outreach drafts | Preserved (historical) | Previous home-services drafts; not used for real-estate campaign |
| `.claude/skills/` | 18 marketing skills | Preserved | Installed from `coreyhaines31/marketingskills` |
| `skills-lock.json` | Skills lock file | Preserved | 18 skills with source + hashes |
| `.commandcode/taste/taste.md` | Empty file | Preserved | No content |
| `.git` (parent `C:\Users\KARTHICK MAYUR`) | Git repo | Not touched | Repo root is the user home directory; no commits yet; project is not an isolated repo |

### Existing directory tree (before setup)

```
onebox marketing/
├── .agents/
│   ├── onebox-international-acquisition.md
│   ├── onebox-wave1-first10-drafts.md
│   ├── onebox-wave1-uae.md
│   └── product-marketing.md
├── .claude/
│   └── skills/            (18 skills)
├── .commandcode/
│   └── taste/taste.md
└── skills-lock.json
```

---

## 2. Existing marketing skills

**Source:** `coreyhaines31/marketingskills` (official repo, MIT).
**Installed location:** `.claude/skills/` (discoverable by OpenCode — confirmed in available skills list).
**Lock file:** `skills-lock.json` (version 1, 18 entries).

| Requested skill | Installed skill | Status |
|---|---|---|
| product-marketing | `product-marketing` | Installed |
| customer-research | `customer-research` | Installed |
| prospecting | `prospecting` | Installed |
| cold-email | `cold-email` | Installed |
| comp-profile | `competitor-profiling` | Installed under official name; `comp-profile` does not exist in repo (404) |
| competitors | `competitors` | **Not installed** — exists in official repo; to install in Phase 3 |
| offers | `offers` | Installed |
| pricing | `pricing` | Installed |
| sales-enable | `sales-enablement` | Installed under official name |
| revops | `revops` | Installed |
| marketing-plan | `marketing-plan` | Installed |
| copywriting | `copywriting` | Installed |
| seo-audit | `seo-audit` | Installed |
| social | `social` | Installed |
| analytics | `analytics` | Installed |

**Additional installed skills (not in requested list):** `content-strategy`, `cro`, `emails`, `marketing-ideas`.

**Verification:** `skills-lock.json` hashes present for all 18. OpenCode system prompt lists all 18 as available skills. `competitors` will be added via official installer `npx skills add coreyhaines31/marketingskills --skill competitors`.

---

## 3. OpenCode configuration and provider

| Item | Finding |
|---|---|
| OpenCode CLI | Installed — `opencode` v1.18.2 (`C:\nvm4w\nodejs\opencode.ps1`) |
| Project config | **None** (no `opencode.json`, `opencode.jsonc`, or `.opencode/opencode.json`) |
| Global config | `~/.config/opencode/opencode.jsonc` contains only `{"$schema": "https://opencode.ai/config.json"}` |
| Global `config.json` | Empty |
| Global plugins | `gk-hooks.js.bak` only (not active) |
| MCP servers | **None configured** |
| Available models | `opencode/*` free models (including `opencode/deepseek-v4.1-flash-free`), `anthropic/*` models |
| Current session model | `opencode/deepseek-v4.1-flash-free` |
| Provider env vars present | `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`, `OPENCODE`, `OPENCODE_PID` |
| Provider verification | `opencode models` returns available models successfully; current session is running on `opencode/deepseek-v4.1-flash-free` |

**Conclusion:** OpenCode is installed and the `opencode` provider is working. No project config exists yet. Phase 2 will add a project `opencode.jsonc` with instructions, skill paths, Context7 MCP, and agent permissions.

---

## 4. Credentials / integrations status

| Integration | Env var(s) needed | Present? | Status |
|---|---|---|---|
| Google Maps Platform / Places API | `GOOGLE_MAPS_API_KEY` | No | **PENDING** — script will be built; requires key |
| Google Sheets API | `GOOGLE_SERVICE_ACCOUNT_FILE` or OAuth client + `GOOGLE_SHEETS_SPREADSHEET_ID` | No | **PENDING** — script + schema will be built; local CSV CRM works now |
| Instantly API v2 | `INSTANTLY_API_KEY` | No | **PENDING** — client will be built from official docs; no sends possible |
| Approval signing key | `APPROVAL_SIGNING_KEY` | No | **PENDING** — human must set; controller fails closed without it |
| Web research | Built-in `websearch` / `webfetch` | Yes | **AVAILABLE** |
| Context7 MCP | No key required | Not configured | Will be added in `opencode.jsonc` |

**No API keys, passwords, OAuth tokens, or credentials are stored in this project.**

---

## 5. Available tooling

| Tool | Version / Status |
|---|---|
| Node.js | v22.12.0 |
| npm / npx | Available |
| Python | 3.13.7 |
| pandas | 3.0.5 |
| requests | Installed |
| lxml | Installed |
| google-api-python-client / google-auth | Installed |
| python-dotenv | Installed |
| openpyxl | Installed during setup (3.1.5) |
| BeautifulSoup4 | Not installed (not required; lxml/regex used) |
| gspread | Not installed (not required; official googleapiclient used) |
| git | Available |
| ripgrep (`rg`) | Not on PATH (not required) |

---

## 6. Legacy assets outside the project folder (read-only reference)

Located in the parent folder `C:\Users\KARTHICK MAYUR\OneDrive\Pictures\buildicy\` — **not moved, not modified, not deleted**.

| File | Contents | Assessment |
|---|---|---|
| `Buildicy_Dubai_Leads.xlsx` | 30 leads (clinics + real estate), scoring guide | Legacy, unverified, different offer (AI funnels/receptionists) |
| `Buildicy_Dubai_Leads_100.xlsx` | 100 rows: 60 real estate, 40 dental; many placeholder rows ("DLD broker list pick") | Legacy, unverified; ~30 named real-estate companies usable as **name seeds only** |
| `Buildicy_Dubai_Leads_50_Contact_Ready.xlsx` | 50 leads (mostly clinics) | Legacy, unverified |
| `Buildicy_Dubai_Outreach_Playbook.docx` | Dubai clinics + real estate AI-funnel playbook | Legacy positioning (AI funnels), not ONEBOX packages |

**Decision:** These files are not imported as verified prospects. Named real-estate companies from the legacy list may be used as discovery seeds and must be independently verified (website, public contact, source URL, audit) before entering the CRM.

---

## 7. Conflicts between existing work and the new master brief

| Topic | Existing project docs | New master brief (authoritative) | Resolution |
|---|---|---|---|
| Wave 1 market | UAE (Dubai → Abu Dhabi → Sharjah) | UAE – Dubai | Dubai first; expansion later |
| Wave 1 industry | Home services (AC, cleaning, plumbing, etc.) | Real estate (agencies, boutique brokerages, independent firms, luxury agencies, property management) | **New brief supersedes**; existing home-services docs preserved as historical |
| Pricing | "Not published — quote per deal (do not invent)" | Starter $399 setup / $149 mo; Growth $699 / $199; Pro $1,999 / $299 | New prices recorded in `config/packages.json`; inclusions still **unconfirmed** and flagged |
| Brand | ONEBOX intl / ORU BOX India | ONEBOX (BUILDICY) | Unchanged |
| Offer scope | Web + digital marketing + AI automation | Website dev, social media management, short-form video/reels, SEO, digital presence management, related digital growth | Recorded; AI automation not listed as a core ONEBOX deliverable in new brief — flagged for clarification |
| Sender | hello@buildicy.com | Not specified in new brief | Retained as existing verified sender until human confirms |
| Tools | Free/freemium only (Apollo etc.) | Google Sheets CRM, Instantly preferred, Google Maps Places API | New stack adopted; existing free-stack notes preserved |

---

## 8. Gaps / decisions needed from human

1. **Package inclusions** for Starter / Growth / Pro are not specified beyond prices. Must be clarified before commercial proposals. Outreach drafts will not invent deliverables per tier.
2. **Google Maps API key** (`GOOGLE_MAPS_API_KEY`) — needed for automated Places discovery.
3. **Google Sheets credentials** — service account JSON or OAuth credentials + spreadsheet ID (or permission to create a new workbook).
4. **Instantly API key** (`INSTANTLY_API_KEY`) + approved sending account — needed for any import/send.
5. **Approval signing key** (`APPROVAL_SIGNING_KEY`) — human-held secret for campaign approval records.
6. **Sender identity / postal address** for compliance footer (existing drafts use `[POSTAL ADDRESS]` placeholder).
7. **Email verification provider** (Instantly built-in verification, Hunter, or other) — policy requires email verification before sending.
8. **Confirmation of target segments** after research (Phase 9) before campaign approval.

---

## 9. What was created in Phase 1

- New directories: `config/`, `data/prospects/`, `data/research/`, `data/crm/`, `data/audits/`, `campaigns/drafts/`, `campaigns/approved/`, `campaigns/sent/`, `scripts/`, `reports/`, `logs/`, `.opencode/agents/`, `.opencode/commands/`.
- This inventory report.
- No existing file was modified, moved, renamed, or deleted.

---

## 10. Phase 1 verdict

**Existing work is preserved and usable.** The project has a strong skills foundation (18 official marketing skills) and a working OpenCode CLI. The main gaps are: project OpenCode config, specialized agents, integration scripts, credentials for Google Maps / Google Sheets / Instantly, and the new Dubai real-estate research + prospect dataset.

**Next:** Phase 2 — create `opencode.jsonc`, add Context7 MCP, verify config; Phase 3 — install `competitors` skill; Phase 4 — create 7 agents.
