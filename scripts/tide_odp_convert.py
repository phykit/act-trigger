"""Tide: convert ODP PTAB decision downloads into data/tide/ptab_decisions.csv (Tide source amendment).

Accepts any mix of:
  - the ODP portal's PTAB Decisions download, as JSON (a response object holding patentTrialDecisionDataBag or
    patentTrialDocumentDataBag, or a bare list of decision records) or as CSV with flattened column names;
  - the API fetch written by scripts/tide_ptab_fetch.py (data/tide/odp_decisions.json.gz).
Files are read from data/tide/raw/ (kept out of git until the amendment says otherwise).

Modes:
  --header     print the field names found in each file, and the distinct values of the decision-type field and the
               trial-type field, and nothing else: no dates, no parties, no counts by date. This is the only read
               allowed before prereg/tide_source_amendment.md is hashed.
  (default)    refuses unless prereg/tide_source_amendment.md exists; then writes data/tide/ptab_decisions.csv
               (trial, kind, date, side, name) and data/tide/ptab_convert_report.md.

Mapping (from the public ODP field list; to be confirmed against --header before the amendment is hashed):
  trial          trialNumber
  trial type     trialTypeCode (or trialMetaData.trialTypeCode): IPR, PGR, CBM kept
  decision type  decisionData.decisionTypeCategory (counting rule 1: the record's own type field)
  issue date     decisionData.decisionIssueDate (counting rule 2)
  owner side     patentOwnerData.patentOwnerName and patentOwnerData.realPartyInInterestName (counting rule 3)
  petitioner     regularPetitionerData.realPartyInInterestName (ODP has no separate petitioner-name field)
Party fields holding several names are split on ";", "|" and line breaks, never on commas (company names contain
commas), before matching, because the shared name normaliser keeps only the text before a semicolon.

The decision-type values mapped to "fwd" and "institution" are fixed in KIND below and in the amendment before any
row is read; any other value is excluded and counted.
RULINGS_SELFTEST=1 runs on synthetic downloads.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
SELFTEST = os.environ.get("RULINGS_SELFTEST") == "1"
BASE = Path(tempfile.gettempdir()) / "tide_odp_selftest" if SELFTEST else ROOT / "data" / "tide"
RAW = BASE / "raw"
AMENDMENT = (BASE if SELFTEST else ROOT / "prereg") / "tide_source_amendment.md"
TRIAL_TYPES = {"IPR", "PGR", "CBM"}
# decisionTypeCategory value -> kind. Confirmed against --header output and fixed in the amendment before hashing.
KIND = {"final written decision": "fwd", "institution decision": "institution",
        "decision to institute": "institution", "decision denying institution": "institution"}
SPLIT = re.compile(r"\s*(?:;|\||\r?\n)\s*")

FIELDS = {
    "trial": ["trialNumber"],
    "trial_type": ["trialTypeCode", "trialMetaData.trialTypeCode"],
    "dtype": ["decisionData.decisionTypeCategory", "decisionTypeCategory"],
    "date": ["decisionData.decisionIssueDate", "decisionIssueDate"],
    "owner_name": ["patentOwnerData.patentOwnerName", "patentOwnerName"],
    "owner_rpi": ["patentOwnerData.realPartyInInterestName"],
    "pet_rpi": ["regularPetitionerData.realPartyInInterestName"],
}


def flatten(rec: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in rec.items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out.update(flatten(v, key))
        elif isinstance(v, list) and v and all(not isinstance(x, (dict, list)) for x in v):
            out[key] = "; ".join(map(str, v))
        elif not isinstance(v, list):
            out[key] = v
    return out


def records_of(obj) -> list[dict]:
    if isinstance(obj, list):
        return [r for r in obj if isinstance(r, dict)]
    if isinstance(obj, dict):
        out = []
        for k in ("patentTrialDecisionDataBag", "patentTrialDocumentDataBag"):
            out += [r for r in obj.get(k, []) or [] if isinstance(r, dict)]
        return out
    return []


def load(path: Path) -> pd.DataFrame:
    if path.suffix == ".csv":
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        # portal CSVs may use dotted, underscored or spaced headers: normalise to dotted paths
        df.columns = [re.sub(r"[_ ]+", ".", c.strip()) for c in df.columns]
        return df
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt") as f:
        obj = json.load(f)
    return pd.DataFrame([flatten(r) for r in records_of(obj)])


def column(df: pd.DataFrame, field: str) -> str | None:
    cols = {c.lower(): c for c in df.columns}
    for cand in FIELDS[field]:
        if cand.lower() in cols:
            return cols[cand.lower()]
    tail = {c.split(".")[-1].lower(): c for c in df.columns}
    leaf = FIELDS[field][0].split(".")[-1].lower()
    # a bare leaf name is accepted only where it cannot belong to the other side
    if field in ("trial", "trial_type", "dtype", "date") and leaf in tail:
        return tail[leaf]
    return None


def files() -> list[Path]:
    fs = sorted(p for p in RAW.glob("*") if p.suffix in (".csv", ".json", ".gz"))
    api = BASE / "odp_decisions.json.gz"
    return fs + ([api] if api.exists() else [])


def header() -> None:
    fs = files()
    if not fs:
        sys.exit(f"No download found in {RAW}/")
    for p in fs:
        df = load(p)
        print(f"## {p.name}\ncolumns ({len(df.columns)}): {sorted(df.columns)}")
        for f in ("dtype", "trial_type"):
            c = column(df, f)
            vals = sorted(df[c].astype(str).str.strip().unique()) if c else "NOT FOUND"
            print(f"{f} -> {c}: {vals}")
        for f in ("trial", "date", "owner_name", "owner_rpi", "pet_rpi"):
            print(f"{f} -> {column(df, f) or 'NOT FOUND'}")
        print()


def names(cell) -> list[str]:
    return [n for n in SPLIT.split(str(cell or "")) if n and n.lower() not in ("nan", "none", "n/a")]


def convert() -> pd.DataFrame:
    if not AMENDMENT.exists():
        sys.exit(f"{AMENDMENT} is not hashed yet: only --header may be run")
    notes: dict[str, int] = {}
    rows = []
    frames = []
    for p in files():
        df = load(p)
        cols = {f: column(df, f) for f in FIELDS}
        missing = [f for f in ("trial", "trial_type", "dtype", "date") if cols[f] is None]
        if missing:
            sys.exit(f"{p.name}: required fields not found: {missing}")
        frames.append(pd.DataFrame({f: (df[c] if c else "") for f, c in cols.items()}))
    d = pd.concat(frames, ignore_index=True)
    notes["decision records read"] = len(d)
    d["trial"] = d["trial"].astype(str).str.strip().str.upper()
    d["trial_type"] = d["trial_type"].astype(str).str.strip().str.upper()
    d = d[d["trial_type"].isin(TRIAL_TYPES)]
    notes["IPR, PGR or CBM"] = len(d)
    d["kind"] = d["dtype"].astype(str).str.strip().str.lower().map(KIND)
    for v, n in d.loc[d["kind"].isna(), "dtype"].astype(str).value_counts().items():
        notes[f"excluded decision type: {v}"] = int(n)
    d = d[d["kind"].notna()]
    d["date"] = pd.to_datetime(d["date"], errors="coerce").dt.date
    notes["no usable issue date"] = int(d["date"].isna().sum())
    d = d[d["date"].notna()]
    for r in d.to_dict("records"):
        for side, cells in (("owner", (r["owner_name"], r["owner_rpi"])), ("petitioner", (r["pet_rpi"],))):
            for cell in cells:
                for n in names(cell):
                    rows.append(dict(trial=r["trial"], kind=r["kind"], date=r["date"], side=side, name=n))
    out = pd.DataFrame(rows, columns=["trial", "kind", "date", "side", "name"]).drop_duplicates()
    notes["party rows written"] = len(out)
    BASE.mkdir(parents=True, exist_ok=True)
    out.to_csv(BASE / "ptab_decisions.csv", index=False)
    rep = ["# PTAB decisions converted from ODP downloads (Tide source amendment)\n\n| Step | Count |\n|---|---|\n"]
    rep += [f"| {k} | {v} |\n" for k, v in notes.items()]
    (BASE / "ptab_convert_report.md").write_text("".join(rep))
    print("".join(rep))
    return out


def selftest() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for p in list(RAW.glob("*")) + [AMENDMENT]:
        p.unlink(missing_ok=True)
    recs = []
    for i in range(40):
        dtype = ["Final Written Decision", "Institution Decision", "Rehearing Decision", "Termination"][i % 4]
        recs.append({"trialNumber": f"IPR2016-{i:05d}", "trialTypeCode": "IPR" if i % 5 else "DER",
                     "patentOwnerData": {"patentOwnerName": f"Owner {i} Inc.", "realPartyInInterestName": f"Owner {i} Inc.; Parent {i} Corp."},
                     "regularPetitionerData": {"realPartyInInterestName": f"Petitioner {i}, Inc.\nAffiliate {i} LLC", "counselName": "x"},
                     "decisionData": {"decisionIssueDate": f"2016-0{1 + i % 9}-1{i % 9}", "decisionTypeCategory": dtype}})
    (RAW / "batch1.json").write_text(json.dumps({"count": 20, "patentTrialDecisionDataBag": recs[:20]}))
    pd.DataFrame([flatten(r) for r in recs[20:]]).rename(columns=lambda c: c.replace(".", "_")).to_csv(RAW / "batch2.csv", index=False)
    header()
    try:
        convert()
        raise AssertionError("convert ran before the amendment was hashed")
    except SystemExit as e:
        assert "not hashed" in str(e)
    AMENDMENT.write_text("synthetic")
    out = convert()
    assert set(out["kind"]) == {"fwd", "institution"}
    assert not out["trial"].str.contains("DER").any() and out["trial"].nunique() > 0
    pet = out[out["side"] == "petitioner"].groupby("trial")["name"].apply(set)
    assert all(any("," in n for n in s) and len(s) == 2 for s in pet), "split on line breaks, not on commas"
    own = out[out["side"] == "owner"].groupby("trial")["name"].nunique()
    assert (own == 2).all(), "owner name plus parent from the RPI field, de-duplicated"
    print("tide_odp_convert self-test passed")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--header", action="store_true")
    a = ap.parse_args()
    if SELFTEST:
        selftest()
    elif a.header:
        header()
    else:
        convert()
