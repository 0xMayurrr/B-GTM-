# REST API Reference

Base URL: `http://127.0.0.1:8000`. Interactive docs: `/api/docs`.

All endpoints except `GET /api/health`, `POST /api/auth/login`, and `POST /api/webhooks/instantly` require `Authorization: Bearer <token>`. Administrative writes require role `admin`; the dashboard token obtained from login has role `admin`.

## Auth
| Method | Path | Notes |
|---|---|---|
| POST | `/api/auth/login` | Body `{"password": "..."}` → `{"token", "role"}` |
| GET | `/api/auth/me` | `{"role"}` |

## Health & dashboard
| Method | Path | Notes |
|---|---|---|
| GET | `/api/health` | `{ok, mode, emergency_stop, worker, live_sending_enabled}` |
| GET | `/api/dashboard` | Real metrics, campaigns, queue counts, pipeline breakdown, recent activity |
| GET | `/api/activity?limit=50` | Activity event feed |
| GET | `/api/events?limit=50` | Email/draft event log (includes `mock` flag) |

## Campaigns
| Method | Path | Notes |
|---|---|---|
| GET | `/api/campaigns` | List with cached approval validation |
| POST | `/api/campaigns` | Create (admin); `daily_limit` capped at policy max (20) |
| GET | `/api/campaigns/{id}` | Campaign detail + approval status |
| PUT | `/api/campaigns/{id}` | Update editable settings (admin) |
| DELETE | `/api/campaigns/{id}` | Delete draft/stopped campaign (admin) |
| POST | `/api/campaigns/{id}/start` | Validate config and queue discovery/research; live mode requires full approval (409 if blocked) |
| POST | `/api/campaigns/{id}/pause` | Pause active campaign |
| POST | `/api/campaigns/{id}/resume` | Resume paused campaign |
| POST | `/api/campaigns/{id}/stop` | Stop and skip queued jobs |
| GET | `/api/campaigns/{id}/metrics` | Per-campaign real metrics |
| GET | `/api/campaigns/{id}/activity` | Campaign activity |
| GET | `/api/campaigns/{id}/jobs` | Campaign job queue |

### Example create payload
```json
{
  "id": "au-sydney-realestate",
  "name": "Sydney Real Estate Agencies",
  "region": "Sydney, Australia",
  "country": "Australia",
  "city": "Sydney",
  "niches": ["Real Estate Agencies"],
  "icp_criteria": {"min_icp_score": 80},
  "package": "Growth",
  "daily_limit": 15,
  "approved_templates": [],
  "consent_basis": ""
}
```
Expansion outside the locked UAE/Dubai real-estate policy scope requires explicit human approval before live sending; mock discovery/audits can be configured freely.

## Leads
| Method | Path | Notes |
|---|---|---|
| GET | `/api/leads?campaign_id=&q=&stage=&min_score=&limit=&offset=` | Paginated search/filter |
| GET | `/api/leads/{id}` | Full lead detail + audit findings + score evidence + events/drafts |
| PATCH | `/api/leads/{id}` | Admin human review: `contact_eligibility_status`, `email_verification_status`, `consent_basis`, `research_notes` |

## Settings, approvals & safety
| Method | Path | Notes |
|---|---|---|
| GET | `/api/settings` | Runtime config, policy limits/permissions, packages, integration statuses, required credentials |
| PUT | `/api/settings` | Admin runtime config (`mode`, `ai_provider`, `ai_model`, `ai_base_url`, `discovery_max_results`, `sender_identity`, `postal_address`) |
| POST | `/api/settings/test-integration/{name}` | Live check for `instantly`, `google_sheets`, `google_maps`, `approval_signing` |
| GET | `/api/approvals` | Approval status for all campaigns |
| GET | `/api/approvals/{campaign_id}` | HMAC validation result (never returns the signing key) |
| GET/POST | `/api/suppression` | List / add permanent do-not-contact entries (admin) |
| POST | `/api/safety/emergency-stop` | Global STOP (admin) |
| POST | `/api/safety/clear-emergency-stop` | Clear STOP; campaigns remain stopped (admin) |

## Webhook
`POST /api/webhooks/instantly` — requires header `X-OneBox-Webhook-Token` equal to `ONEBOX_WEBHOOK_TOKEN` (503/401 fail-closed when unset/mismatched). Maps Instantly event names to `sent`, `delivered`, `bounced`, `replied`, `opt_out`, `complaint`, `meeting_booked`, `auth_failure`. Events are deduplicated by `event_id`/`id` or payload hash.
