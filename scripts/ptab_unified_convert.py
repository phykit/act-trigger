"""Convert a Unified Patents portal PTAB export into data/tide/ptab_decisions.csv (Moon-T rule 2, source amended 2 Dec 2026).

The USPTO ODP key could not be obtained, so the PTAB trial list comes from a CSV exported by the operator from the
Unified Patents portal (free research account). Only public-record fields are carried forward: trial number, decision
kind, decision date, side and party name. The raw export stays out of git (data/tide/raw/ is ignored); only the
converted file is committed.

Input:  every *.csv under data/tide/raw/ (several exports are concatenated and de-duplicated by trial).
Output: data/tide/ptab_decisions.csv with columns trial, kind, date, side, name, one row per party, the schema read by
        scripts/moon_t_ptab.py. kind is "fwd" where the export gives a final written decision date, else "other".
        data/tide/ptab_convert_report.md lists the columns found, the mapping used and the counts at each step.

Column names in the portal export are not documented, so headers are matched by pattern. If a required field cannot
be matched, or matches ambiguously, the script stops and prints the headers so the mapping can be fixed by hand
(--map field=Header overrides a single field). Party cells holding several names are split on ";", "|" or new lines.
Petitions filed by Unified Patents itself are dropped: Unified does not name its members, so no parent can be found.

Window: decisions dated 1 April 2013 to 30 June 2025, the Federal Circuit window in rule 1.
RULINGS_SELFTEST=1 runs on a synthetic export.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
SELFTEST = os.environ.get("RULINGS_SELFTEST") == "1"
RAW = Path(tempfile.gettempdir()) / "ptab_unified_selftest" / "raw" if SELFTEST else ROOT / "data" / "tide" / "raw"
OUTDIR = RAW.parent if SELFTEST else ROOT / "data" / "tide"
START, END = "2013-04-01", "2025-06-30"

# field -> header patterns, most specific first; matched case-insensitively against normalised headers
PATTERNS = {
    "trial": [r"^(case|trial|proceeding)\s*(number|no|#|id)?$", r"(case|trial|proceeding)\s*(number|no)"],
    "petitioner": [r"^petitioner(s)?(\s*name(s)?)?$", r"petitioner(s)?\s*(\(normali[sz]ed\)|entity|party)", r"petitioner"],
    "owner": [r"^(patent\s*owner|respondent)(s)?(\s*name(s)?)?$", r"(patent\s*owner|respondent)(s)?\s*(\(normali[sz]ed\)|entity|party)",
              r"patent\s*owner|respondent"],
    "fwd_date": [r"^(fwd|final\s*(written\s*)?decision)\s*date$", r"(fwd|final\s*(written\s*)?decision).*date",
                 r"date.*(fwd|final\s*(written\s*)?decision)"],
}
OPTIONAL = {
    "status": [r"^(case\s*)?status$", r"status"],
    "type": [r"^(case|trial|proceeding)?\s*type$", r"type"],
}
SPLIT = re.compile(r"\s*(?:;|\||\n)\s*")
UNIFIED = re.compile(r"\bunified\s+patents?\b", re.I)


def norm(h: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[_\-.]+", " ", str(h))).strip().lower()


def pick(headers: list[str], pats: list[str]) -> str | None | list[str]:
    for p in pats:
        hits = [h for h in headers if re.search(p, norm(h))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            return hits
    return None


def mapping(headers: list[str], overrides: dict[str, str]) -> dict[str, str]:
    m, problems = {}, []
    for field, pats in {**PATTERNS, **OPTIONAL}.items():
        if field in overrides:
            if overrides[field] not in headers:
                problems.append(f"--map {field}={overrides[field]!r}: no such header")
            m[field] = overrides[field]
            continue
        got = pick(headers, pats)
        if isinstance(got, list):
            if field in PATTERNS:
                problems.append(f"{field}: ambiguous, matches {got}")
        elif got:
            m[field] = got
        elif field in PATTERNS:
            problems.append(f"{field}: no header matches")
    if problems:
        sys.exit("Cannot map the export's columns:\n  " + "\n  ".join(problems) +
                 f"\nHeaders found: {headers}\nRerun with --map field=Header for each field listed.")
    return m


def parse_date(s: pd.Series) -> pd.Series:
    d = pd.to_datetime(s.astype(str).str.strip().replace({"": None, "nan": None, "None": None}),
                       errors="coerce", format="mixed", dayfirst=False)
    return d.dt.date.astype("string")


def convert(raw: pd.DataFrame, m: dict[str, str]) -> tuple[pd.DataFrame, dict]:
    notes = {"export rows": len(raw)}
    df = raw.copy()
    df["_trial"] = df[m["trial"]].astype(str).str.strip().str.upper().str.replace(r"\s+", "", regex=True)
    df = df[df["_trial"].str.match(r"^(IPR|PGR|CBM)\d{4}-\d{5}$")]
    notes["rows with an IPR, PGR or CBM trial number"] = len(df)
    df = df.drop_duplicates("_trial")
    notes["distinct trials"] = len(df)
    df["_date"] = parse_date(df[m["fwd_date"]])
    fwd = df[df["_date"].notna()]
    notes["trials with a final written decision date"] = len(fwd)
    fwd = fwd[(fwd["_date"] >= START) & (fwd["_date"] <= END)]
    notes[f"of which dated {START} to {END}"] = len(fwd)
    rows = []
    for rec in fwd.to_dict("records"):
        for side, col in (("petitioner", m["petitioner"]), ("owner", m["owner"])):
            names = [n for n in SPLIT.split(str(rec.get(col, "") or "")) if n and n.lower() not in ("nan", "none")]
            for n in names:
                if side == "petitioner" and UNIFIED.search(n):
                    notes["Unified Patents petitioner rows dropped"] = notes.get("Unified Patents petitioner rows dropped", 0) + 1
                    continue
                rows.append(dict(trial=rec["_trial"], kind="fwd", date=rec["_date"], side=side, name=n.strip()))
    out = pd.DataFrame(rows, columns=["trial", "kind", "date", "side", "name"]).drop_duplicates()
    notes["party rows written"] = len(out)
    notes["trials with no owner name"] = int(fwd["_trial"].nunique() - out.loc[out["side"] == "owner", "trial"].nunique())
    return out, notes


def load(raw_dir: Path) -> pd.DataFrame:
    files = sorted(raw_dir.glob("*.csv"))
    if not files:
        sys.exit(f"No export found: put the Unified Patents CSV in {raw_dir}/ (kept out of git)")
    return pd.concat([pd.read_csv(f, dtype=str, keep_default_na=False, encoding_errors="replace") for f in files],
                     ignore_index=True)


def synthetic() -> pd.DataFrame:
    rows = []
    for i in range(60):
        fwd = f"{2014 + i % 12}-0{1 + i % 9}-15" if i % 4 else ""
        rows.append({"Case Number": f"IPR{2013 + i % 12}-{i:05d}", "Case Status": "FWD Entered" if fwd else "Settled",
                     "Petitioner": "Unified Patents, LLC" if i % 10 == 0 else f"Alpha Corp; Beta GmbH {i}",
                     "Patent Owner": f"Owner Holdings {i} LLC", "Final Decision Date": fwd, "Filing Date": "2013-05-01"})
    rows.append(dict(rows[1]))  # duplicate trial from a second export
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", action="append", default=[], help="field=Header override (trial, petitioner, owner, fwd_date)")
    a = ap.parse_args()
    overrides = dict(x.split("=", 1) for x in a.map)
    raw = synthetic() if SELFTEST else load(RAW)
    m = mapping(list(raw.columns), overrides)
    raw = raw.rename(columns={v: f"__{k}" for k, v in m.items()})
    m = {k: f"__{k}" for k in m}
    out, notes = convert(raw, m)
    OUTDIR.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUTDIR / "ptab_decisions.csv", index=False)
    L = ["# PTAB decisions from the Unified Patents export (Moon-T rule 2)\n\n",
         "| Step | Count |\n|---|---|\n", *[f"| {k} | {v} |\n" for k, v in notes.items()],
         f"\nWritten: {len(out)} party rows, {out['trial'].nunique()} trials, "
         f"{out[['trial', 'date']].drop_duplicates()['date'].nunique()} distinct decision dates.\n"]
    (OUTDIR / "ptab_convert_report.md").write_text("".join(L))
    print("".join(L))
    if SELFTEST:
        assert set(out["kind"]) == {"fwd"} and out["date"].between(START, END).all()
        assert not out["name"].str.contains("Unified Patents").any(), "Unified petitions dropped"
        assert out.groupby("trial")["side"].apply(lambda s: "owner" in set(s)).all(), "every trial keeps its owner"
        assert (out[out["side"] == "petitioner"].groupby("trial").size() == 2).all(), "multi-party cells split"
        assert notes["Unified Patents petitioner rows dropped"] == 3 and notes["distinct trials"] == 60
        print("ptab_unified_convert self-test passed")


if __name__ == "__main__":
    main()
