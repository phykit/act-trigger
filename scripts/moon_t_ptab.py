"""Moon-T rule 2: PTAB final written decisions, parties resolved to a listed parent (names and dates only; no price).

Input: data/tide/ptab_decisions.csv (trial, kind, date, side, name), written by scripts/ptab_unified_convert.py from
the operator's Unified Patents portal export (the USPTO ODP key could not be obtained; source amended 2 Dec 2026). Only kind "fwd" (final written decisions) is used.

Per party and decision date, in rule 4 order:
  - the party is itself a listed issuer (EDGAR name match): read by Tide v1, so its events are calibration events
    (rule 2); counted and not written;
  - B1, Exhibit 21: the listed filer whose Exhibit 21 in a 10-K filed in the three years to the decision names the
    party (appeals_common.ex21_parent_pit, as Earth v2 item 6);
  - B2, GLEIF: the party's ultimate (else direct) parent, listed by EDGAR name match, relationship started on or before
    the decision date (resolver.gleif_entity / gleif_parent, the appellate point-in-time rule).
Tier A (PTAB mandatory notices) is not available from the export and is not built (rule 4, limitation).

Output: data/moon_t/ptab_sides.csv in the sides.csv schema (scripts/moon_t_sides.py appends it) and
data/moon_t/ptab_summary.md. RULINGS_SELFTEST=1 runs on synthetic decisions with the helpers' own stubs.
"""
from __future__ import annotations

import datetime as dt
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from appeals_common import ROOT, SELFTEST, edgar_tickers, ex21_parent_pit, log, match_listed  # noqa: E402
from resolver import Gleif, gleif_entity, gleif_parent  # noqa: E402

PTAB = ROOT / "data" / "tide" / "ptab_decisions.csv"
OUT = Path(tempfile.gettempdir()) / "moon_t_ptab_selftest" if SELFTEST else ROOT / "data" / "moon_t"
COLS = ["forum", "ruling", "inv", "date", "side", "name", "tier", "issuer", "lines", "cik",
        "fallback_lines", "fallback_issuer", "fallback_cik", "link_dated"]


def resolve(dec: pd.DataFrame, tick: pd.DataFrame, g: Gleif) -> tuple[pd.DataFrame, dict]:
    d = dec[dec["kind"] == "fwd"].copy()
    d["date"] = pd.to_datetime(d["date"]).dt.date
    notes = {"final written decision party rows": len(d)}

    def bump(k: str) -> None:
        notes[k] = notes.get(k, 0) + 1

    rows, gcache = [], {}
    for r in d.itertuples(index=False):
        name = str(r.name)
        if match_listed(name, tick):
            bump("party itself listed (Tide v1 calibration; not written)")
            continue
        ex = ex21_parent_pit(name, r.date, tick)
        if ex.get("status") == "resolved" and ex.get("ticker"):
            rows.append(dict(tier="B1", ticker=ex["ticker"], cik=str(int(ex["cik"])) if ex.get("cik") else "",
                             link_dated=True, r=r))
            bump("B1, Exhibit 21")
            continue
        if name not in gcache:
            ent = gleif_entity(g, name)
            gcache[name] = gleif_parent(g, ent["lei"]) if ent and ent.get("status") == "found" else None
        par = gcache[name]
        hit = match_listed(par["name"], tick) if par and par.get("name") else None
        if hit and par.get("start") and par["start"] <= r.date.isoformat():
            rows.append(dict(tier="B2", ticker=hit["ticker"], cik=str(int(hit["cik"])), link_dated=True, r=r))
            bump("B2, GLEIF")
        elif hit and not par.get("start"):
            rows.append(dict(tier="B2", ticker=hit["ticker"], cik=str(int(hit["cik"])), link_dated=False, r=r))
            bump("B2, GLEIF without a start date (sensitivity only)")
        elif hit:
            bump("B2, GLEIF relationship started after the decision")
        else:
            bump("not resolved")
    out = pd.DataFrame([dict(forum="ptab", ruling=x["r"].trial, inv="", date=x["r"].date.isoformat(), side=x["r"].side,
                             name=x["r"].name, tier=x["tier"], issuer=f"US:{x['ticker']}", lines=f"US:{x['ticker']}",
                             cik=x["cik"], fallback_lines="", fallback_issuer="", fallback_cik="",
                             link_dated=str(x["link_dated"])) for x in rows], columns=COLS)
    both = out.groupby(["ruling", "issuer"])["side"].nunique()
    bad = set(both[both > 1].index)
    notes["same parent on both sides of a trial (left to rule 8, which drops them)"] = len(bad)
    return out, notes


def synthetic() -> pd.DataFrame:
    tick = edgar_tickers()
    names = list(tick["title"].astype(str).head(20)) + [f"Widget Unit SYNTH{i:03d} GmbH" for i in range(20)]
    rows = []
    for i in range(200):
        day = dt.date(2015, 1, 5) + dt.timedelta(days=7 * i)
        kind = "fwd" if i % 3 else "institution"
        rows.append(dict(trial=f"IPR{i:05d}", kind=kind, date=day, side="owner", name=names[i % len(names)]))
        rows.append(dict(trial=f"IPR{i:05d}", kind=kind, date=day, side="petitioner", name=names[(i * 7 + 3) % len(names)]))
    return pd.DataFrame(rows)


def main() -> None:
    if not SELFTEST and not PTAB.exists():
        sys.exit("data/tide/ptab_decisions.csv is absent: convert the Unified Patents export with scripts/ptab_unified_convert.py")
    dec = synthetic() if SELFTEST else pd.read_csv(PTAB, dtype=str, keep_default_na=False)
    tick = edgar_tickers()
    g = Gleif(OUT / "gleif_selftest.json" if SELFTEST else ROOT / "data" / "resolver" / "gleif_cache.json")
    out, notes = resolve(dec, tick, g)
    if not SELFTEST:
        g.save()
    OUT.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT / "ptab_sides.csv", index=False)
    L = ["# Moon-T PTAB sides (rule 2; names and dates only)\n\n", "| Step | Rows |\n|---|---|\n"]
    L += [f"| {k} | {v} |\n" for k, v in notes.items()]
    L.append(f"\nWritten: {len(out)} rows, {out['issuer'].nunique()} parents, "
             f"{out[['issuer', 'date']].drop_duplicates().shape[0]} distinct (parent, decision date).\n")
    (OUT / "ptab_summary.md").write_text("".join(L))
    log(f"PTAB sides: {len(out)} rows; {notes}")
    if SELFTEST:
        assert notes["final written decision party rows"] > 0 and set(out.columns) == set(COLS)
        assert len(out) > 0 and (out["tier"].isin(["B1", "B2"])).all() and not (out["issuer"] == "").any(), "B1 links written"
        assert notes.get("party itself listed (Tide v1 calibration; not written)", 0) > 0, "listed parties excluded"
        log("moon_t_ptab self-test passed")


if __name__ == "__main__":
    main()
