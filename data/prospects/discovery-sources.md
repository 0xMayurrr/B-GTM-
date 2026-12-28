# Discovery Sources — Dubai Real Estate (MISSION 001)

**Compiled:** 2026-12-26  
**Target:** 100 real Dubai real-estate companies (agencies, boutique brokerages, luxury agencies, property management)  
**Rows written:** 100 to `data/prospects/prospects.csv`  
**Websites resolved & verified (homepage title/content match):** 49  
**Website unresolved (directory-listed only):** 51

## Sources used

| Key | URL | Accessed |
|---|---|---|
| dubai_real_estate_directory | https://www.dubairealestatedirectory.com/ | 2026-12-26 |
| dubai_real_estate_directory_guide | https://www.dubairealestatedirectory.com/best-real-estate-agencies-dubai | 2026-12-26 |
| top_brokers_all | https://top-real-estate-brokers.com/best-agencies-in-dubai | 2026-12-26 |
| top_brokers_rentals | https://top-real-estate-brokers.com/best-agency-for-rentals-dubai | 2026-12-26 |
| top_brokers_luxury | https://top-real-estate-brokers.com/best-agency-for-luxury-property-dubai | 2026-12-26 |
| top_brokers_marina | https://top-real-estate-brokers.com/best-agencies/dubai-marina | 2026-12-26 |
| brokeragefinder | https://www.brokeragefinder.ae/brokerages | 2026-12-26 |
| propsearch_agents | https://www.propsearch.ae/dubai-real-estate-agents | 2026-12-26 |

## Method

- Company names, areas, RERA ORNs and deal/listing counts were read from the public directory pages above on 2026-12-26. Deal counts and ORNs are directory-reported third-party data and are recorded as context in `notes`, not as independently verified facts.
- Ratings/review counts from the directory were **not** copied into the CRM (left blank) so scoring stays conservative.
- Website domains were resolved only by fetching public homepages and confirming the page title/content matches the brand and mentions Dubai/UAE (evidence cached in `data/prospects/website-resolution.json`). No email addresses were guessed; public emails are collected by `scripts/audit_site.py` from published pages only.
- No LinkedIn scraping, no logins, no paywall/CAPTCHA bypass; rate-limited requests with a BUILDICY User-Agent.

## Limits

- Directory entries (deal counts, reviews, ORNs) may lag or contain errors; treat as discovery context until independently verified.
- Unresolved websites must be found via human-reviewed web search or official registers before those rows can score well.
- Scoring and outreach still require audits, email verification, suppression/eligibility checks and human campaign approval.
