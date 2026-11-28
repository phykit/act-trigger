# Project Aether: parking note

Date: 28 November 2026. Status: **PARKED**. No specification has been frozen, no listing date has been collected and no price has been read. The brief is recorded unchanged at `docs/TASK_aether_2026-11-28.md` (SHA-256 29c14aba10b3dca4f9f51cd5aab322065dd1ba8cdb075e4e918d6b37dc509d6b), with this note alongside it.

## 1. Decision

Aether is parked until the Tide and Moon-T verdicts are in. D-AE-0 is not taken: Aether would break two agreed orders, being i) the order of 30 October 2026 (Water, Air register, Love) and ii) the "decide first" order of 28 November 2026, under which Tide and Moon-T run on historical data first and finishing the UK study waits for their verdicts. The decision to revisit is to be taken on the Moon-T result; reopening Aether is a new operator decision and is not automatic.

## 2. Reasons

i) **A2 and A3 are likely to be UNSCORABLE.** The decisive statistics exclude the 104 draft-judgments series. If that screen was close to complete for UKSC and EWCA Civ hand-downs with a listed party from 2012 to 2025, few events remain, and those that do are the less newsworthy ones, which are the least likely to react on hand-down day. At a reaction rate of about 37 per cent, A2's floor of 30 needs about 80 matched listed events outside the 104.

ii) **A1 tests the wrong instrument.** Learning the hand-down date carries no information about which way the judgment will go, so a timing premium should appear in implied volatility rather than in squared equity returns, and the prior for an abnormal equity return on the listing day is close to zero. Cheap historical data on LSE single-stock options are not available, so a positive A1 could not be traded in the shares.

iii) **A1 overlaps work already seen (EWCA).** Under one day's notice the EWCA listing day falls inside the embargo window that the draft-judgments study has already measured. Variance is a different statistic from the signed return; however, the two are not independent.

iv) **Listing-date error goes to the heart of A1.** A1 is a statistic for a single day, whilst Wayback snapshots give only an upper bound on the listing date. Any gap misdates the event, not only a gap above two trading days.

v) **A3 is unlikely to pass.** The litigants that react are either large caps, where drift after day 0 is unlikely, or thinly traded AIM names, where twice the Corwin and Schultz spread per leg is likely to absorb any drift. A3 is also scorable only if A2 is.

vi) **Matching and sources may block it outright.** No free point-in-time LSE issuer list from 2012 has been identified (section 3 of the brief, "confirm reachability"). Exact normalised name matching will miss common variants of company names. D-AE-4 (routing subsidiaries to listed parents) is effectively required by the Moon-T parent-matching position, and it depends on point-in-time annual-report subsidiary lists collected by hand.

## 3. Corrections to make if Aether is reopened

i) **Phase 0 counts.** Count events after removing the 104, separately for A1 (which needs a listing date) and A2 (which does not); A2's power test must not depend on listing-date coverage.

ii) **Phase 0 coverage checks.** Measure how often the UKSC future-judgments page was archived, by year, and the median snapshot gap; confirm whether a point-in-time issuer list can be reached from the runner; report the share of events lost to survivorship in yfinance, which is expected to be worse from 2012 to 2018.

iii) **A1 dating.** Either exclude events with any snapshot gap, or define the listing event as the window from the last snapshot without the case to the first snapshot with it; state the rule in the specification.

iv) **A3 floor.** State in the specification that A3 is UNSCORABLE unless A2's floor is met.

v) **Pre-registration disclosure.** State that excluding the 104 removes the most newsworthy events, and that this bias works against finding an effect.

## 4. Routes on reopening

| Route | What it involves | Cost |
|---|---|---|
| A. Phase 0 only, as a gate | Counts only, using free sources and no prices: events after removing the 104 by court and year, snapshot frequency and gap, and whether the issuer list can be reached. Close on power if fewer than 30 reacting events are expected | Low; a few hours |
| B. Redesign | Move A2 into Earth or Moon-T as a UK arm; drop A3; recast A1 as descriptive evidence for the draft-judgments article rather than as a trading test | Moderate |

## 5. Register entries

- `docs/INVESTIGATION.md`: Aether row status changed from "Backlog" to "Parked 28 November 2026 pending the Tide and Moon-T verdicts", pointing to the brief and this note.
- No specification hash is recorded; nothing has been frozen.
