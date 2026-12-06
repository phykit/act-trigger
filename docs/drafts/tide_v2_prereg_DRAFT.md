# DRAFT, not frozen: Project Tide v2 (Tide with a survivorship-corrected security master)

Status: draft of 28 November 2026 for operator review. It must be frozen before Tide v1's PTAB arm is run, so that neither version can be chosen after the event.

## Relationship to Tide v1

Tide v2 is Tide v1 (`prereg/tide_prereg.md`, SHA-256 23a74a67...) with three changes and no others. Every rule not mentioned here is Tide v1's rule, word for word.

1. **Security master and prices (replaces Tide v1 item 6 and limitation 1).** Parties are matched against EDGAR's current company list plus EODHD's active and delisted US lists, on normalised name and listing dates; daily prices come from EODHD. A delisted company is kept if its price history covers 260 trading days before day 0 and ten after.
2. **Parties (adds to Tide v1 item 3).** A side whose named party is not itself listed is resolved to its listed parent by tiers B1 and B2 as defined in the Moon-T specification (a 10-K Exhibit 21 filed in the three years to day 0 that names the party; a GLEIF parent relationship in force on day 0), in that order. Tier A (court disclosure) has no PTAB source other than the real parties in interest, which Tide v1's counting rule 3 already reads, so it adds nothing here. Tier C (AI) is not used in Tide v2.
3. **Secondary statistics (adds).** The volatility-scaled net return SN (Moon-T rule 12), the date-clustered bootstrap and the Kolari and Pynnonen test are reported beside Tide v1's statistics. They do not decide Tide v2.

## Joint decision rule (binds Tide v1 and v2)

- Tide v1's PTAB final-written-decision arm remains primary and is the row entered in the Holm family with Moon-T.
- A trading claim from Tide needs SUPPORT under v1 and under v2. SUPPORT under v1 alone is reported as "Support, not robust to survivorship" and is not paper-traded.
- Both versions are run once, on the same fetch of PTAB decisions, after both specifications are frozen.

## Multiple testing (programme rules 4 and 4.6)

Tide adds one row to the programme's Benjamini and Hochberg family when it reports: Tide v1's final-written-decision arm, decided jointly with v2 under the rule above. It is stated against the m recorded in the governance file at the freeze: 113 after Moon-T's row (v1.55), so 114 unless another thread's row is entered first. The institution arm (secondary) and the Earth arm (companion) add no rows. Under Moon-T rule 15 Tide is tested at 0.05, Moon-T having not been supported. Rule 4.6 (attainability): the decision uses a bootstrap of 10,000 draws on at least 100 reacting events, so the smallest attainable p is below 0.001 and the test can reach 0.05.

*Owner's statement under programme rule 4.2 (6 December 2026; answers governance section 7 vi)).* The Moon-T and Tide Holm family enters the programme family as two rows, one per primary hypothesis: Moon-T (entered at governance v1.55, m 112 to 113) and Tide (one row at this freeze). Moon-T takes a row although its registered outcome is UNSCORABLE, because its deciding statistic was computed on returns and reported (primary SN, bootstrap p 0.640; `results/moon_t_result_2026-12-03.md`). Rule 4.3 excludes only gate and census results, which are fixed before any return is read; leaving out a test whose returns were read would let it drop out of the family after the fact. Each row carries its own deciding p-value; rule 15's Holm step governs Tide's own verdict and is not replaced. This is the owner's statement; the governance file recorded it at v1.55 (rule 4.2).

## Source (3 December 2026)

Both versions read the PTAB records under the Tide source amendment (`docs/drafts/tide_source_amendment_DRAFT.md`, to be hashed as `prereg/tide_source_amendment.md` before any PTAB record is read).

## Pre-mortem (operator, 3 December 2026)

1. **Costs are the binding risk.** Moon-T (run of 3 December 2026, `results/moon_t_result_2026-12-03.md`) found positive drift before costs (mean SG +0.355, bootstrap p 0.011, 76 events) and none after: the median Corwin and Schultz round trip of 1.94% consumed all of it (mean SN -0.054, p 0.640). Tide uses the same cost gate. If Tide fails, the likeliest reason is that the continuation is real but smaller than the round trip; a SUPPORT (GROSS ONLY) outcome is to be read that way and is not a Support.
2. **Corwin and Schultz may overstate the cost.** On 13 Moon-T events with Databento quotes the quoted median round trip was 0.20% against Corwin and Schultz's estimate on the same events. That comparison is a reported variant on 13 events, decides nothing here, and does not change Tide's cost rule; quoted-spread costs can only be tested under a fresh pre-registration (operator, 3 December 2026: on the intake list).
3. **Anticipation.** Final written decisions are often foreseeable from institution and the oral hearing (Tide v1 limitation 4), so day-0 reactions may be rarer and smaller than in Earth.

## Operator inputs (operator, 4 December 2026, before any PTAB record was read)

Tide v1 left these blank; they are set here and bind both versions under the joint rule. Neither changes either verdict.

1. **Minimum net effect worth trading: 0.50% per trade.** A joint Support goes to paper trading only if Tide v1's primary mean N per five-day trade is at least 0.50% after costs, in addition to Tide v1's holdout condition (holdout mean N above zero). A Support below 0.50% is reported as "Support, below the minimum net effect" and is not traded.
2. **Sizing for the paper log:** inverse volatility, 5% of reference capital at the median stock's sigma, at most four concurrent events (as Moon-T).
3. **Pre-mortem:** above (ratified 3 December 2026).

## Implementation choices (owner, 3 December 2026; confirmed by the operator, 4 December 2026)

`scripts/tide_v2.py` implements the three changes; its self-test (synthetic prices) gives SUPPORT with drift and KILL without, and uses the EODHD-delisted and Exhibit 21 paths. These choices settle what the text above leaves open. Items 1 and 3 to 6 were confirmed as drafted; item 2 was changed by the operator:

1. **Matching.** Earth v1's normaliser, exact match. An EDGAR listing is preferred when a name matches several; a name matching several EODHD codes, none in EDGAR, is excluded and counted.
2. **Earnings screen for delisted companies.** A company found only in EODHD's lists is given an SEC filer number from EDGAR's full company index (`cik-lookup-data.txt`, all filers including former ones), matched on Earth v1's normalised name and kept only if exactly one number matches; Tide v1's 8-K item 2.02 screen then applies. An event whose company still has no unique number is kept, unscreened, flagged and counted in the report.
3. **GLEIF links.** Tier B2 requires a relationship start date on or before day 0; an undated link is excluded (Moon-T kept such links for a sensitivity only).
4. **Prices and costs.** EODHD adjusted closes for the stock and SPY, and the cost gate's Corwin and Schultz spread on EODHD highs and lows scaled to the adjusted close, as Moon-T.
5. **Reused tickers.** EODHD may reuse a delisted company's code for a later listing; an event is kept only if the code's history covers 260 sessions before day 0 and ten after, which does not by itself rule out a reused code. Stated as a limitation.
6. **Secondary bootstrap.** Clustered by decision date, 10,000 draws, Tide v1's seed 20261030.
