# act-trigger: notes for Claude sessions

Pre-registered court-ruling event studies (Apple, Orange, Earth, Moon, Fire, Wood, Storm, Metal,
Tide, Water, Air, Moon-T). Specifications in `prereg/` are frozen and hashed: never edit a frozen
specification, its results or its fetched inputs; changes go in a new, dated amendment.

## Programme governance (in force from 2 December 2026)

The research programme across `phykit/fntn`, `phykit/act-trigger` and `phykit/fundamental-analysis` runs under four rules adopted by the operator. Governing copy: Google Drive, folder "FNTN research", `programme_governance_2026-12-02.md`, which also holds the full ownership register. Where this summary and that file differ, that file governs. This section is maintained by the governance chat; other sessions propose changes to it rather than make them.

1. **Intake freeze.** No new research thread is opened until Homonoia, Eunomia and Praxidike have reported gate 0. Opening a thread means naming an idea, a prior-art sweep, a test plan, a pre-registration, a census, code or a data purchase. A new idea is logged as one line in the governance file and nothing more. Widening an open thread's scope counts as opening a thread; scope approved before 2 December 2026 stands. **Scoped lifts (operator, 3 and 4 December 2026):** the freeze is lifted for the Painters line and the Ocean line (all acts), the Tomatoes line (prior art and Phase 0 counts from free data only; no prices, returns or data spend before a frozen pre-registration and a further lift) and the Estonia line (naming, prior art, overlap screening and test plans only; no data, census, code or testing). Every other idea stays frozen.
2. **One owning chat per thread.** Only the owning chat edits a thread's pre-registration, rules or gate, commits to its branches, dispatches its workflows, or records its verdict. Any other session may read and may draft a proposed change as text; it does not commit. Before working on a thread, check its owner; if this session is not the owner, say so and stop at a proposal. Duplicate work by a non-owner is retired, not merged by the non-owner. A scheduled task acts for the thread's owning chat, within its written prompt only; it may not edit a pre-registration, rules or gate, or record a verdict.
3. **Order of work.** Tier 1: Tide (as at 3 December 2026, Moon-T is UNSCORABLE and Elpis is stopped). Tier 2: gate 0 for Eunomia and Praxidike, Homonoia's next step (its gate passed), Zeus Z3's returns-test pre-registration (drafting only; its gate passed), trial 22 and study 4 in `phykit/fundamental-analysis`, and the Painters, Ocean, Tomatoes and Estonia lines within their lifts, only where they need nothing from the operator that competes with Tier 1. Tier 3, on hold: Horkos, Peitho, Tyche, Angelia, Nomos, Moon-O, the Water/Moon article and Aether. Monitoring (Event Horizon, the NDX trend overlay, the de-gross forward log and the Air watchdog) is unaffected.
4. **Multiple testing.** The programme BH family stands at m = 112. Before any freeze, the owning chat states the rows added and the resulting m. A failed gate stops the thread and is not amended to pass; one fix for a defect found before any result is read is allowed if recorded before the re-run. A closed or parked thread re-opens only through a fresh pre-registration after the freeze lifts.

**Owners of threads in this repository:** Moon-T (UNSCORABLE, 3 December 2026) and Tide (Tier 1), Claude Code session https://claude.ai/code/session_017ZjhGGsFpwtXmssaPfByza from 6 December 2026 (previously the chat "key one"; governance file v1.40); the Air watchdog and the key register below, the chat "Important one"; Moon-O, the Water/Moon article and Aether, on hold and unassigned. The duplicate Moon-T scripts (`event_set.py`, `moon_t_run.py`) are retired by the owning chat, not by this note.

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
| `EODHD_API_KEY` | EOD Historical Data, EOD All World (monthly plan) | Prices, active and delisted security master | moon_t (main); security_master, listing_dates, moon_t_prep, parents_extra, tier_c, tier_c_retry, eu_probe, ie_probe, itc_probe, ptab_probe (resolver-probe) |
| `DATABENTO_API_KEY` | Databento | Quoted-spread cost variant for Moon-T (reported variant only) | moon_t (main); moon_t_prep (resolver-probe) |
| `OPENFIGI_API_KEY` | OpenFIGI | Identifier mapping for parent matching | parents_extra (resolver-probe) |
| `COMPANIES_HOUSE_API_KEY` | UK Companies House | PSC register for UK parent matching | not yet read by any workflow |
| `AWS_DEPLOY_ROLE_ARN` | AWS (account pyskyt, eu-west-2) | GitHub OIDC role `gha-court-monitor-deploy` | monitor_deploy (main) |
| `ALERT_EMAIL` | AWS SNS | Address for court-monitor alerts | monitor_deploy (main) |
| `USPTO_ODP_API_KEY` | USPTO Open Data Portal | PTAB data for Tide | tide (main); **not yet stored** (Tide is parked behind this key) |

Databento: the secret was renamed from `DATABENTO_API` to `DATABENTO_API_KEY` on 2 Dec 2026 to match
the workflows; the old name no longer exists.

## Keys held outside GitHub

- AWS Systems Manager Parameter Store, eu-west-2: `/court-monitor/github-token` (SecureString;
  fine-grained GitHub token, act-trigger only, Actions and Contents read-only) and
  `/court-monitor/watchdog-state` (written by the watchdog).

## court-monitor (monitor/)

Hourly AWS Lambda watchdog for Project Air, deployed with `monitor-deploy` (manual only, GitHub
OIDC, no AWS keys in GitHub). The AWS trust policy matches GitHub's ID-qualified subject
`repo:phykit@134169215/act-trigger@1431613267:ref:refs/heads/main`; the name-only form is refused.
Setup and checks: `monitor/README.md`.
