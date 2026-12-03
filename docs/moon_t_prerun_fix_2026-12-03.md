# Moon-T: pre-result implementation fix, 3 December 2026

Recorded before the nstar stage is re-run and before the run stage; no event return has been read. The frozen
specification (`prereg/moon_t_prereg.md`, SHA-256 `b289cff79272af929003d0ca4affbd2f67161979fac627ed4a36a28c8609cb5d`)
is unchanged. This is the one pre-result defect fix allowed by programme rule 4; the script is brought into line with
the frozen text, and nothing in the specification is reinterpreted.

The first nstar stage (run 47002528385, commit f5ba737, control-day returns only) exposed two defects in
`scripts/moon_t.py`:

1. **delta.** The script held `DELTA = 0.25`, the value before the operator decision of 3 December 2026, so
   `nstar.json` recorded n* 214. The frozen operator input 1 is delta 0.40 (n* 84 at D 1.47). Fixed: `DELTA = 0.40`.
2. **Earnings screen (rule 9).** For 258 SEC filers the CIK was sent to EDGAR's submissions endpoint without its
   10-digit zero padding, the request returned 404, and the issuer was silently treated as having no earnings dates,
   so rule 9's screen was not applied to those issuers' control days (and would not have been applied to their events).
   Fixed: the CIK is padded to 10 digits; any remaining lookup failure is listed in `nstar.json` and the result file
   (`sec_earnings_failures`) instead of passing silently.

The first `nstar.json` (delta 0.25, unscreened control days) is superseded by the re-run and kept in the branch
history. D may change slightly because screened control days are removed; that change is computed on control days
only, as rule 13 requires.

Also fixed before any run, in the workflow only: outputs are staged one path at a time, and the push helper pushes
to the branch the workflow runs on (commit 34fbdfa).
