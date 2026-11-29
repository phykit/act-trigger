# act-trigger: notes for Claude sessions

Pre-registered court-ruling event studies (Apple, Orange, Earth, Moon, Fire, Wood, Storm, Metal,
Tide, Water, Air, Moon-T). Specifications in `prereg/` are frozen and hashed: never edit a frozen
specification, its results or its fetched inputs; changes go in a new, dated amendment.

## API keys and secrets (GitHub Actions repository secrets)

Values live only in Settings > Secrets and variables > Actions. Never print, log or commit a
value. Store anything identifying (including email addresses) as a **secret**, not a variable:
this repository is public, its workflow logs are public, and only secrets are masked in logs.
When a workflow starts using a new key, add a row here in the same commit.

| Secret | Service | Used for | Read by (branch) |
|---|---|---|---|
| `COURTLISTENER_TOKEN` | CourtListener (Free Law Project; EDU account `psykitt`) | Opinions, dockets, RECAP | air, appeals, cl_check, metal, legora_bundle, water_coder (main) |
| `GOVINFO_API_KEY` | GovInfo (api.data.gov) | Federal Circuit opinions and parties | govinfo_cafc, govinfo_parties, govinfo_probe, opinion_sources, legora_bundle, water_coder (main) |
| `SEC_CONTACT` | SEC EDGAR (User-Agent contact, not a key) | Company tickers, Exhibit 21 | air, appeals, disclosure, metal, tide, legora_bundle, water_coder (main) |
| `ANTHROPIC_API_KEY` | Anthropic API | Water coder 3 (AI stakes coding) | water_coder (main) |
| `EODHD_API_KEY` | EOD Historical Data, EOD All World (monthly plan) | Prices, active and delisted security master | moon_t (ci/moon-t-dispatch); security_master, listing_dates, moon_t_prep, parents_extra, tier_c, tier_c_retry, eu_probe, itc_probe (resolver-probe) |
| `DATABENTO_API` | Databento | Quoted-spread cost variant for Moon-T | **none: see mismatch below** |
| `OPENFIGI_API_KEY` | OpenFIGI | Identifier mapping for parent matching | parents_extra (resolver-probe) |
| `COMPANIES_HOUSE_API_KEY` | UK Companies House | PSC register for UK parent matching | not yet read by any workflow |
| `AWS_DEPLOY_ROLE_ARN` | AWS (account pyskyt, eu-west-2) | GitHub OIDC role `gha-court-monitor-deploy` | monitor_deploy (main) |
| `ALERT_EMAIL` | AWS SNS | Address for court-monitor alerts | monitor_deploy (main) |
| `USPTO_ODP_API_KEY` | USPTO Open Data Portal | PTAB data for Tide | tide (main); **not yet stored** (Tide is parked behind this key) |

**Open mismatch (29 Nov 2026).** The stored secret is `DATABENTO_API`, but `moon_t.yml` on
`ci/moon-t-dispatch` and `resolver-probe` reads `secrets.DATABENTO_API_KEY`, which does not exist
and resolves to an empty string. Fix one side before Moon-T runs: rename the secret to
`DATABENTO_API_KEY` (preferred, matching the other `_API_KEY` names), or change the workflow.

## Keys held outside GitHub

- AWS Systems Manager Parameter Store, eu-west-2: `/court-monitor/github-token` (SecureString;
  fine-grained GitHub token, act-trigger only, Actions and Contents read-only) and
  `/court-monitor/watchdog-state` (written by the watchdog).

## court-monitor (monitor/)

Hourly AWS Lambda watchdog for Project Air, deployed with `monitor-deploy` (manual only, GitHub
OIDC, no AWS keys in GitHub). The AWS trust policy matches GitHub's ID-qualified subject
`repo:phykit@134169215/act-trigger@1431613267:ref:refs/heads/main`; the name-only form is refused.
Setup and checks: `monitor/README.md`.
