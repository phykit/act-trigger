# Result: Project Moon-T (the parent channel, tested as a trade net of costs)

Run 2026-12-03 against prereg/moon_t_prereg.md, SHA-256 b289cff79272af929003d0ca4affbd2f67161979fac627ed4a36a28c8609cb5d. n* recorded 2026-12-03T00:48:26+00:00 before any event return: D = 1.4722 on 20804 control days, delta 0.4, n* = 84.

## Counts

- Input rows 2920; named parties after rule 5: 2853; events placed: 1981; with a usable window: 1771; reacting: 96.
- Exclusions, merges and line choices: named parties with tiers naming different issuers (highest tier kept) (8); no line with a session on day 0 and 260 prior sessions (rules 7 and 16a) (327); home-market line used: KO (91); home-market line used: SHE (50); home-market line used: LSE (190); home-market line used: TW (81); home-market line used: SHG (23); home-market line used: HK (43); home-market line used: KQ (8); home-market line used: XETRA (129); home-market line used: AS (10); home-market line used: SW (18); home-market line used: PA (35); rows merged into one event per (issuer, day 0) (496); overlapping event (rule 8) (40).
- Window status: ok (1771); stale price (rule 9 screen) (113); window incomplete or no benchmark model (97).
- Benchmark model used (rule 8a): fund (1872); index (12).
- Reacting calibration events (rule 6): 4; GLEIF links without start dates: 0.
- Confirmatory reacting events: primary 76 (with costs 76), holdout 16; by exchange: US (61); XETRA (3); KO (3); TW (3); LSE (2); PA (2); SHG (1); AS (1).
- Deployability (operator input 2, at least 25 a year): confirmatory reacting events with costs per year 2006 (1); 2007 (1); 2008 (1); 2009 (1); 2010 (3); 2011 (6); 2012 (5); 2013 (8); 2014 (6); 2015 (5); 2016 (5); 2017 (11); 2018 (9); 2019 (2); 2020 (3); 2021 (3); 2022 (6).

## Decision (rules 14 to 18)

| Sample | Events (clusters) | Mean | Median | Mean without largest 5% | Bootstrap p |
|---|---|---|---|---|---|
| Primary, SN (decides) | 76 (69) | -0.054 | -0.240 | -0.241 | 0.640 |
| Primary, SG (gross) | 76 (69) | +0.355 | +0.181 | +0.171 | 0.011 |
| Holdout, SN | 16 (16) | -0.369 | -0.322 | -0.608 | 0.897 |

Holm (rule 15): Moon-T is run before Tide, so it is tested at 0.025; Holm-adjusted p = 1.000. Kolari and Pynnonen adjusted t -0.228 (one-sided p 0.590; mean cross-correlation of residuals +0.014), reported, not deciding.

Registered outcome: **UNSCORABLE**

## Variants (rule 20; reported, never deciding)

| Sample | Events (clusters) | Mean | Median | Mean without largest 5% | Bootstrap p |
|---|---|---|---|---|---|
| US lines only (rule 7 before the 29 November amendment) | 64 (57) | -0.062 | -0.240 | -0.287 | 0.641 |
| Exchange: AS | 1 (1) | -0.753 | -0.753 | n/a | 1.000 |
| Exchange: KO | 3 (3) | +0.301 | +0.274 | -0.891 | 0.369 |
| Exchange: LSE | 2 (2) | +1.681 | +1.681 | n/a | 0.000 |
| Exchange: PA | 2 (2) | +0.172 | +0.172 | n/a | 0.256 |
| Exchange: SHG | 1 (1) | -1.028 | -1.028 | n/a | 1.000 |
| Exchange: TW | 3 (3) | -1.117 | -1.348 | -1.838 | 1.000 |
| Exchange: US | 61 (54) | -0.074 | -0.251 | -0.312 | 0.652 |
| Exchange: XETRA | 3 (3) | +0.318 | +0.312 | -0.649 | 0.370 |
| Forum: cafc | 18 (16) | -0.508 | -0.241 | -0.753 | 0.941 |
| Forum: eu | 24 (23) | +0.162 | -0.324 | -0.073 | 0.281 |
| Forum: itc_fd | 13 (12) | -0.234 | -0.132 | -0.681 | 0.723 |
| Forum: itc_id | 17 (15) | +0.057 | -0.468 | -0.264 | 0.431 |
| Forum: scotus | 4 (4) | +0.809 | -0.271 | -0.438 | 0.316 |
| Tier: B2 | 2 (2) | -1.295 | -1.295 | n/a | 1.000 |
| Tier: B3 | 1 (1) | -0.456 | -0.456 | n/a | 1.000 |
| Tier: C | 5 (5) | -0.330 | -0.563 | -1.070 | 0.743 |
| Tier: direct | 68 (62) | +0.009 | -0.148 | -0.197 | 0.483 |
| Long only | 43 (41) | -0.181 | -0.456 | -0.428 | 0.778 |
| Directly listed parties | 68 (62) | +0.009 | -0.148 | -0.197 | 0.483 |
| Parent-resolved parties | 8 (8) | -0.587 | -0.510 | -1.073 | 0.917 |
| Raw (unscaled) N | 76 (69) | +0.004 | -0.010 | -0.007 | 0.276 |
| Earnings-screened issuers only (US filers; rule 9 as amended) | 31 (31) | +0.028 | -0.314 | -0.176 | 0.461 |
| Calibration events alone | 4 (4) | -0.237 | -0.583 | -1.169 | 0.673 |
| GLEIF links without start dates | 0 | | | | |
| Bootstrap clustered by parent firm | 76 (68) | -0.054 | -0.240 | -0.241 | 0.643 |
| At most five events per parent | 76 (69) | -0.054 | -0.240 | -0.241 | 0.630 |
| ITC final determinations at the end of Presidential review | 14 (14) | -0.923 | -0.880 | -1.122 | 1.000 |

Quoted-spread cost (Databento, US exchange lines, entries from 1 May 2018): run; estimated cost of new requests US$0.00 (cap US$20.00).

| Sample | Events (clusters) | Mean | Median | Mean without largest 5% | Bootstrap p |
|---|---|---|---|---|---|
| Same events, Corwin and Schultz cost | 13 (12) | +0.189 | +0.091 | -0.007 | 0.161 |
| Same events, quoted cost | 13 (12) | +0.567 | +0.352 | +0.371 | 0.002 |

Median round-trip cost: Corwin and Schultz +1.94%; quoted +0.20%.

## Benchmark coverage (rule 8a)

| Market | Fund (rows, first) | Index (rows, first) |
|---|---|---|
| AS | IAEX.AS (5376, 2005-11-23) | AEX.INDX (6160, 2003-01-01) |
| HK | 2800.HK (5897, 2003-01-02) | HSI.INDX (5900, 2003-01-02) |
| KO | 069500.KO (5783, 2003-06-24) | KS200.INDX (5947, 2003-01-01) |
| KQ | 229200.KO (2736, 2015-10-01) | KQ11.INDX (5947, 2003-01-01) |
| LSE | ISF.LSE (6043, 2003-01-02) | BUK100P.INDX (4123, 2010-09-17) |
| PA | CAC.PA (6123, 2003-01-02) | FCHI.INDX (6139, 2003-01-01) |
| SHE | 159919.SHE (3525, 2012-05-28) | 000300.SHG (4348, 2008-12-31) |
| SHG | 510300.SHG (3527, 2012-05-28) | 000300.SHG (4348, 2008-12-31) |
| SW | CSSMI.SW (5975, 2003-01-03) | SSMI.INDX (6011, 2003-01-03) |
| TW | 0050.TW (5636, 2003-11-25) | TWII.INDX (5943, 2003-01-01) |
| US | SPY.US (6018, 2003-01-02) | GSPC.INDX (6018, 2003-01-02) |
| XETRA | EXS1.XETRA (6077, 2003-01-02) | GDAXI.INDX (6080, 2003-01-02) |

## Limitations

As the specification's pre-mortem: survivorship in EODHD's delisted coverage; GLEIF relationship periods; entry at the close of day +1; no borrow cost; common industry shocks across dates not modelled; Tier C ownership recall; acquirer completion dates; thin ADR and OTC lines; parent concentration; home-market lines unhedged for currency, with benchmark funds of differing tracking quality and a session's lag on US decisions.
