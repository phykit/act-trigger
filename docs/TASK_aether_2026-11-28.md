# Task brief: Project Aether (UK hand-down notice and post-hand-down drift), act-trigger repository

Operator: S. Kittson. Brief of 28 November 2026. Status: brief only. No specification is frozen, no listing date has been collected and no price has been read under this brief. To be recorded unchanged in `docs/` before any work starts.

## 0. Basis and limits

i) Aether is already a backlog row in `docs/INVESTIGATION.md`. Question: does the public hand-down notice of one week (UK Supreme Court) or one day (Court of Appeal) move the litigant, and is there drift after hand-down? Data named there: Find Case Law, the UKSC future-judgments archive on the Wayback Machine, and LSE prices via yfinance. This brief turns that row into a specification plan. It does not change the agreed order of 30 October 2026 (Water, Air register, Love), so taking Aether forward ahead of Love is an operator decision (D-AE-0).
ii) Related work that has **already been seen**. The draft-judgments event study in `phykit/fundamental-analysis` (`docs/draft_judgments/PREREG.md`; files under `analysis/draft_judgments/` on branch `freeze/draft-judgments`) read, for 104 series of UK hand-downs from 2005 to 2025 with a listed party: the embargo-window movement and the hand-down-day reaction. It did **not** compute listing-day variance or returns after the reaction window. Aether's outcomes are therefore unseen, but its conditioning variable (which events reacted on hand-down day) has been seen for those series. Section 4 deals with this.
iii) The repository's rules apply: a specification is never edited; a change is a new, separately hashed version; results are appended; the cross-thread cost gate (`prereg/cost_gate_prereg.md`) binds any trading claim.

## 1. Questions and registered signs

- **A1, notice effect.** On the day a hand-down is publicly listed, is the litigant's squared abnormal return (and abnormal volume) higher than on ordinary days in its estimation window? Registered sign: positive. This is a UK counterpart to Apple, with one difference that makes it sharper. In the United States the opinion day is uncertain; in the UK the date becomes public on a known day, so any timing premium should be released then.
- **A2, post-hand-down drift.** Among events that react on hand-down day (abs(z_0) of at least 2), does the price continue in the day-0 direction over trading days +1 to +5? Registered sign: positive. This is the Earth design on UK courts.
- **A3, trade test.** The A2 position (long or short the litigant in the day-0 direction, close of day 0 to close of day +5), net of twice the Corwin and Schultz spread per leg under the cost gate, with Tide's two guards: the median net return is above zero, and the mean stays above zero once the largest five events are removed.

## 2. Population

- Courts: UK Supreme Court (UKSC) and Court of Appeal, Civil Division (EWCA Civ). The High Court and the Competition Appeal Tribunal are excluded because their hand-down notice is neither uniform nor reliably archived.
- Window: 1 January 2012 to 31 October 2026 for the primary population, subject to the listing-date coverage found in Phase 0.
- Inclusion, mechanical: a reserved judgment in which a party is a company admitted to the LSE Main Market or AIM on the hand-down date, matched by exact normalised name (removing "plc", "limited" and role labels) against an LSE issuer list current at the date; or a party that is a subsidiary named in the parent's annual-report list of principal subsidiaries, routed to the listed parent (a secondary arm, as Moon). A party that cannot be matched mechanically is excluded and listed; nothing is hand-picked.
- The 104 draft-judgment series are **not** the primary population (section 4).

## 3. Data

| Item | Source | Note |
|---|---|---|
| Judgments, parties, court, hand-down date | Find Case Law API (The National Archives) | Free, no key; neutral citation gives court and date |
| UKSC listing date | UKSC "future judgments" page, archived snapshots on the Wayback Machine; UKSC press releases | Listing date = first snapshot or notice naming the case for hand-down. Snapshot gaps make the listing date an upper bound; the gap is recorded per event |
| EWCA listing date | Court of Appeal daily cause lists or hand-down lists as published on the judiciary website, archived snapshots | Expected to be the binding constraint: coverage of archived lists before about 2020 may be thin |
| Hand-down time of day | The judgment's own hand-down statement, or the cause list | Sets day 0 as the same day (before 16:30 London) or the next trading day |
| Prices and volume | yfinance `.L` tickers, daily | Free; survivorship in currently listed tickers is a stated limitation |
| Market model | FTSE All-Share index, as the draft-judgments study | Estimation window of 250 trading days ending 30 days before the listing date |
| Spreads | Corwin and Schultz (2012) from daily high and low | As the cost gate |
| Issuer list | LSE instrument list, or EDGAR-equivalent UK source **[confirm reachability from the runner]** | Point-in-time where possible |

A source that blocks automated access is recorded as blocked, not worked around.

## 4. Handling what has already been seen

- The primary population is built mechanically from Find Case Law (section 2), not from the draft-judgments list, and its decisive statistics are computed only on events that are **not** among the 104 series.
- The 104 series form a companion arm, reported but unable to decide Aether, as Tide's Earth arm is.
- `aether_prereg.md` states what the analyst has seen: the draft-judgments results (the mean aligned embargo-window return was not significantly different from zero; 44 of 104 window returns ran towards the outcome; the size of the hand-down reactions) and the Phase 1 rate of reacting events (7 of 19, which has been read).

## 5. Statistics

- **A1.** For each event, R = AR²(listing day) divided by the mean AR² over the estimation window; primary statistic the mean of log R across events; one-sided permutation p against 10,000 draws of a random non-event day per event; seed fixed in the specification. Secondary: abnormal volume on the listing day; UKSC and EWCA separately (the notice periods differ).
- **A2.** Mean signed CAR(+1, +5) = sign(AR_0) times CAR(+1, +5) over reacting events; one-sided bootstrap p, 10,000 draws. Secondary: CAR(+1, +10); the share of events continuing; long and short separately.
- **A3.** Net return per event = signed CAR(+1, +5) less twice the event's Corwin and Schultz spread; mean, median, and mean without the largest five.

## 6. Decision rule (proposed; fixed before the run)

| Outcome | A1 | A2 | A3 |
|---|---|---|---|
| SUPPORT | p at most 0.05 with at least 40 events | p at most 0.05 with at least 30 reacting events | Cost-gate mean above zero and both Tide guards met, with at least 30 reacting events |
| KILL | p above 0.05 with the floor met | As A1 | Floor met and any condition failed |
| UNSCORABLE | Floor not met | Floor not met | Floor not met |

## 7. Power, stated before any data are collected

If the Phase 1 rate (about 37 per cent of series reacting) held, and the UKSC and EWCA share of the 104 series were about two thirds, the existing list would supply about 25 reacting events, below A2's floor. The mechanical register widens the population but adds unmatched and unlisted parties. **Phase 0 must count recoverable listing dates and matched events before any price is fetched**, and Aether closes on power at Phase 0 if A2's expected reacting count is below 30 (the fundamental-analysis convention, D20-7 a′). A1 has the better chance, because it uses every listed event and not only those that react.

## 8. Implementation

- Files: `prereg/aether_prereg.md` (hash recorded in `README.md` and the INVESTIGATION row); `scripts/aether_register.py` (Find Case Law and listing dates; no prices); `scripts/aether.py` (statistics); `data/aether/register.csv`; `results/aether_result_<date>.md` and its events file; workflow `.github/workflows/aether.yml` on GitHub Actions.
- Self-test on synthetic data (`RULINGS_SELFTEST=1`), writing nothing under `results/`, as the other threads do.
- Every listing date is recorded with its source URL and snapshot timestamp, so the audit trail shows that only public information was used.

## 9. Sequence

1. **Phase 0, counts only.** Build the register; count judgments, matched listed parties and recoverable listing dates by court and year, and the median snapshot gap. No prices. Close on power if section 7's test fails.
2. **Specification.** Write and hash `aether_prereg.md` from this brief and the Phase 0 counts, with the operator's decisions in section 11.
3. **Run once** in Actions; append the result; update the README and INVESTIGATION status.
4. If A2 or A3 is SUPPORT, the next step is a forward arm in Air (UK rulings after the freeze date), not a re-run.

## 10. Compliance

Public information only. UKSC hand-down dates are published about a week ahead, so their imminence is public; the content of an embargoed draft is not, and nothing in Aether uses or approaches it. This is consistent with the operator's own draft-judgments article, which argues that dealing on an embargoed draft is caught by UK MAR and section 52 of the Criminal Justice Act 1993.

## 11. Operator decisions before the specification is frozen

- D-AE-0: take Aether forward ahead of Love (the agreed order of 30 October 2026).
- D-AE-1: courts (UKSC and EWCA Civ only, or add the High Court with a documented listing source).
- D-AE-2: the window, after Phase 0's coverage counts.
- D-AE-3: the event floors in section 6.
- D-AE-4: whether the parent arm (subsidiary routed to listed parent) is included, and from what source.
- D-AE-5: the closure-on-power rule in section 7.

## 12. Principal risks

- **Too few events.** The likeliest outcome is UNSCORABLE or closure at Phase 0, especially for A2 and A3.
- **Listing-date error.** Archived snapshots give an upper bound on the listing date; a gap of several days blurs A1. Events with a gap above two trading days are reported separately.
- **Thin trading.** Many AIM litigants trade thinly; Corwin and Schultz spreads will be wide, and A3 may fail on cost alone.
- **Survivorship.** yfinance holds mostly current listings; delisted litigants drop out.
- **Overlap with seen work.** The draft-judgments study has already shown the size of the reactions; the companion arm cannot decide anything for that reason.
