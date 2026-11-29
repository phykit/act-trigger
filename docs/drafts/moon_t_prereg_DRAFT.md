# DRAFT, not frozen: Project Moon-T (the parent channel, tested as a trade net of costs)

Status: draft of 28 November 2026 for operator review. It is not a specification until it is copied to `prereg/moon_t_prereg.md`, hashed and committed, and nothing under it may be run before then. The operator inputs in the last section must be filled first. One session owns this draft and commits to it; any other session proposes changes to the operator rather than committing them (operator decision, 29 November 2026).

## Question

When the party to a Supreme Court, Federal Circuit or ITC Section 337 merits decision is a listed company or a subsidiary of one, and that company's share price makes a large idiosyncratic move over the two days the decision is published, does the move continue over the following five trading days by enough to pay for trading it? (Pooled scope adopted by the operator on 28 November 2026. Correction of the same evening: the 1,335 Earth v2 matches are calibration under rule 6, so the eligible pool is about 530 new appellate links plus 859 ITC party-events on US lines, about 1,390; PTAB parent-resolved parties are added to close the gap, and the specification is frozen only when the eligible count supports n*.)

## What the analyst has seen (disclosure)

1. Moon (Supreme Court parents, run 4): 37 events, mean signed drift +2.57% (p 0.026), +1.11% without NantKwest, median +0.6% to +0.8%, before costs.
2. Earth v2's parent arm: 11 reacting events, +6.63% (p 0.082).
3. Earth v2's direct-party reacting events: per-event standard deviation of signed five-day drift about 16%; Moon's about 10%.
4. Resolver probe counts (`data/resolver/probe_summary.md`), which contain no prices or returns.

Every event in items 1 and 2 is a calibration event (rule 6) and is excluded from the confirmatory sample.

## Universe

1. Rulings: the Earth v2 universe (`data/appeals/universe.csv`): Supreme Court October Terms 2005 to 2024 from SCDB, and Federal Circuit precedential opinions 1 April 2013 to 30 June 2025 from GovInfo.
2. PTAB final written decisions are added to the pooled scope (operator decision, 28 November 2026, after the eligible count was corrected to about 1,390 against about 2,500 required): parties resolved to a listed parent by a tier other than direct listing. Parties that are themselves listed were read by Tide v1, so their reacting events are calibration events under rule 6. The USPTO key is now required before freezing.
2a. **ITC Section 337 (pooled, operator decision of 28 November 2026).** Merits events from the USITC Investigations Database System bulk file: the ALJ's initial determination on violation and the Commission's final determination (Violation or No Violation), with complainants and respondents still in the investigation on the event date (`data/itc/`). Day 0 is the date of the determination. The end of the 60-day Presidential review is reported as a variant and never decides. An initial and a final determination in the same investigation are separate events but share one bootstrap cluster (rule 14).
3. Holdout: decisions dated 1 January 2023 onwards. They are reported separately and never pooled with the primary sample.

## Parent events (the resolver)

4. A parent event is a side whose named party is not itself a listed issuer but is resolved to a listed parent by one of these links, each in force on day 0:
   - **A, court disclosure.** The parent named in that party's Federal Circuit certificate of interest, Supreme Court Rule 29.6 statement or PTAB mandatory notice, filed before day 0.
   - **B1, Exhibit 21.** As Earth v2 item 6: the listed filer whose Exhibit 21, in a 10-K filed in the three years to day 0, names the party (one filer with all hits, or at least 80% of at least three).
   - **B2, GLEIF.** The party's LEI, matched by normalised legal or other name to a single record, and its ultimate (else direct) accounting consolidating parent, where the relationship period starts on or before day 0 and has not ended. A link without a start date is excluded from the confirmatory sample and reported as a sensitivity.
   - **C, AI resolution.** Two independent AI coders, blind to prices, each citing a source document dated before day 0; accepted only if both name the same listed parent.
   - **B3, acquirer (added 29 November 2026, before any price was read).** For a party whose own line had been delisted on day 0, the acquirer recorded in Wikidata as its owner, where that acquirer is US-listed and its line traded on day 0; the target's last EODHD trading date is the proxy for completion of the acquisition.
5. Where tiers disagree, the highest tier wins (A, then B1, then B2, then B3, then C), and the disagreement is counted.
6. **Calibration events.** Any (ticker, day 0) that appears among Moon run 4's 37 events or among Earth v2's events with a computed window (either arm, reacting or not, since Earth's events file reports every event's return) is a calibration event (wording aligned on 29 November 2026 with the eligible-count correction of 28 November, which treats all 1,335 Earth v2 matches as calibration). Calibration events are reported but excluded from every confirmatory statistic.
7. **Security master and prices (amended 29 November 2026 by operator decision, before any price was read).** EDGAR's current company list plus EODHD's active and delisted lists for US, LSE, Xetra, Euronext Paris and Amsterdam, SIX, Korea (KO and KQ), Tokyo, Hong Kong, Taiwan, Shanghai and Shenzhen, matched on normalised name and listing dates; daily prices from EODHD. Each event uses one line per issuer: the home-market primary listing where it traded on day 0, otherwise the US line (including OTC and ADR lines). Returns are in the line's own currency; no currency hedge is applied. Quoted spreads for the variant in rule 20 come from Databento (Nasdaq TotalView-ITCH, `XNAS.ITCH`, one-minute subsampled best bid and offer), which begins on 1 May 2018 and covers US exchange-listed lines only; Databento is not a price source for any deciding statistic.
8. One event per (issuer, day 0), whichever line rule 7 selects; the overlap rule of Tide item 5 applies.
8a. **Benchmarks.** Each line's market model, screen and hedge use its own market's benchmark, fixed here: US SPY; LSE ISF (FTSE 100); Xetra EXS1 (DAX); Paris CAC (Amundi CAC 40 UCITS ETF); Amsterdam IAEX (AEX); SIX CSSMI (SMI); KO KODEX 200; KQ 229200 (KODEX KOSDAQ150; it listed in 2015, so earlier events use the KOSDAQ index under the substitution below); Tokyo 1306 (TOPIX); Hong Kong 2800 (Tracker Fund); Taiwan 0050; Shanghai 510300 (CSI 300); Shenzhen 159919 (CSI 300). If a fund's EODHD history does not cover the estimation window, the market's headline index on EODHD (.INDX) is used instead, and the substitution is reported. The index for LSE lines is the Cboe UK 100 price index (BUK100P), because EODHD carries no FTSE 100 index (code check of 29 November 2026).
8b. **Day 0 across time zones.** Day 0 is the first session of the line's own market that opens after the decision is published: the decision date itself for US lines and for European lines on EU judgments (delivered in the Luxembourg morning); the next local session for Asian lines on US-dated ITC and US court decisions, and for any line where the decision date is not a local trading day.

## Definitions

9. **Market model, sigma, timing and screens.** As Tide items 1 and 2 (two-day reaction R = AR(0) + AR(+1); z = R / (sigma x sqrt 2); reacting if |z| >= 2; the line's benchmark (rule 8a) within plus or minus 2% on both days; for US filers, no 8-K item 2.02 within two business days; for other issuers, no results announcement on EODHD's earnings calendar within two local sessions). Entry at the close of day +1 for every court, because no historical source timestamps the decisions.
10. **Gross return.** G = sign(R) x CAR(+2, +6), beta-hedged with the line's benchmark (rule 8a).
11. **Cost.** The cost gate (`prereg/cost_gate_prereg.md`) as Tide item 5: N = G minus twice the Corwin and Schultz spread on the stock and |beta| times twice the benchmark's.
12. **Volatility-scaled net return (the tradeable statistic).** SN = N / (sigma x sqrt 5), with sigma the stock's trailing 60-day residual volatility measured to day -1, so that neither reaction day enters it (as Tide). This is the return of a position sized to equal risk across events.
13. **Reference dispersion.** The standard deviation of the scaled five-day residual return over the same companies' non-event days (the control days of Tide item 6), computed before any event return, on gross returns (costs are specific to events, so control days carry none). It sets the event count required by rule 16.

## Statistics and decision rule

14. **Inference.** A bootstrap over events clustered by day 0 and, for ITC events, by investigation (all events sharing a date or an investigation are drawn together), 10,000 draws, seed 20261128; one-sided p is the share of draws at or below zero. The Kolari and Pynnonen adjusted test is reported beside it.
15. **Family.** Moon-T and Tide v1's PTAB final-written-decision arm are one family. Holm at 5%: the smaller p is tested at 0.025, the larger at 0.05. If Moon-T is run before Tide, it is tested at 0.025 now, and Tide later at 0.025 unless Moon-T is not supported, in which case Tide is tested at 0.05.
16a. **Delisted lines.** A party matched to a delisted EODHD line is used only if that line has a closing price on day 0 and on 260 trading days before it; otherwise the parent link (B1 or B2) applies. Counts of each case are reported.
16. **Required events.** n* = ((1.645 + 0.842) x D / delta)^2, where D is the reference dispersion (rule 13) and delta is the operator's minimum scaled effect worth trading. It is computed and recorded before any event return is read.
17. **Support.** Mean SN above zero; Holm-adjusted p below 0.05; median SN above zero; mean SN after removing the largest 5% of events, and at least two (as Tide, with which Moon-T forms one Holm family), above zero; at least n* confirmatory reacting events with costs.
18. **SUPPORT (GROSS ONLY)**, **Kill**, **Unscorable** (fewer than n* events) and **Inconclusive**: as Tide.
19. **Holdout and forward.** A Support goes to paper trading only if the holdout's mean SN is also above zero. From the day this specification is frozen, the resolver runs inside Air, and every forward parent event is logged with its quoted spread and borrow availability from an Interactive Brokers paper account.
20. **Variants reported, never deciding.** US lines only (the rule before the 29 November amendment); by forum (Supreme Court, Federal Circuit, ITC initial determination, ITC final determination); ITC Presidential-review end; directly listed parties versus parent-resolved parties; long-only; raw (unscaled) mean N; by tier (A, B1, B2, C); by court; calibration events alone; GLEIF links without start dates; bootstrap clustered by parent firm; at most five events per parent. **Quoted-spread cost (operator decision, 29 November 2026):** for confirmatory reacting events on US exchange-listed lines with entry on or after 1 May 2018 whose stock and SPY have Databento quotes, N is recomputed with the cost of each leg set to the median quoted relative spread, (ask - bid) / mid, over 15:30 to 16:00 New York time on the entry day (+1) plus the same on the exit day (+6), in place of twice the Corwin and Schultz spread; the Corwin and Schultz cost on the same events is reported beside it. The variant's Databento spend is estimated with Databento's cost endpoint before any download and is capped at US$20; above the cap the variant is reported as not run.

## Known limitations (stated before the run)

- Survivorship: EODHD's delisted coverage is incomplete; the share of parties resolved to a parent with no price history is reported.
- GLEIF reports current structures with relationship periods that are not always complete; links without dates are excluded from the confirmatory sample.
- Entry at the close of day +1 forgoes continuation on day +1 where the decision was public earlier.
- Borrow cost is not estimated; the long-only variant shows what survives without shorts.
- Decisions of the same date are clustered in the bootstrap, but common industry shocks across dates are not modelled.
- Tier C (AI coders): model recall of corporate ownership can be wrong or anachronistic. Mitigated by the calibration gate (precision of accepted links at least 0.90, false links on known-unlisted parents at most 0.10), agreement of two blind coders, and the requirement that the named US line traded on the ruling date. The coders see no prices but may know a case's outcome; they are asked only about ownership. Tier C is reported as its own variant (rule 20).
- Acquirers (rule 16a): the target's last EODHD trading date is the proxy for completion of its acquisition, so links near completion can be misdated by a few days.
- ADR and OTC lines found through OpenFIGI are thin; spreads are within the cost gate, but borrow is often unavailable. The long-only variant shows what survives without shorts.
- Concentration: a few parents (for example Dr. Reddy's and Alphabet) carry many events, which clustering by date does not address. Reported, never deciding: a bootstrap clustered by parent firm, and the result with at most five events per parent.
- Shortfall: if confirmatory reacting events fall below n*, the result is Unscorable. delta is not relaxed and no resolver tier is added after any price is read.
- Tokyo: EODHD offers no Tokyo exchange list and no line for the 1306 fund (code check of 29 November 2026), so Japanese issuers are traded on their US lines; the Tokyo entry in rule 8a is inactive.
- Home-market lines (rule 7, amended 29 November 2026): returns are unhedged for currency; benchmark funds differ in tracking quality by market; Asian lines react a session later than US lines to US decisions, so overnight news can intrude. Reported, never deciding: US lines only, the original rule.
- Quoted-spread variant: Databento's history starts on 1 May 2018 and covers US exchange-listed lines only, so it carries neither OTC nor home-market lines (the thin lines the variant would most usefully test); `XNAS.ITCH` is the Nasdaq book rather than the consolidated NBBO, so for stocks listed elsewhere the quoted spread is wider than the NBBO and the variant is conservative.
- Rule 16a requires a closing price on day 0 and on 260 trading days before it; the 28 November count checked only that the line traded on the ruling date, so the confirmatory count under 16a will be lower.

## Operator inputs (required before freezing)

1. **delta**, the minimum scaled effect worth trading. Set by the operator on 28 November 2026: 0.25 (a quarter of the stock's five-day residual volatility; about 0.65% for a stock with 1.15% daily residual volatility). To be confirmed or changed (0.30 is the alternative considered) after the power analysis of 29 November 2026 reports D and n* on the eligible sides, and before the freeze; the power analysis reads control-day returns only, never an event return.
2. **Deployability**: at least 25 confirmatory events a year. Accepted by the operator, 28 November 2026.
3. **Sizing for the paper log**: inverse volatility, 5% of reference capital at the median sigma, at most four concurrent events. Accepted by the operator, 28 November 2026.
4. **Pre-mortem**: the limitations above, including the six added on 28 November 2026 (Tier C, acquirer dates, thin ADR lines, parent concentration, shortfall, rule 16a history), ratified by the operator on 28 November 2026.
