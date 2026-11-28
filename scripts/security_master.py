"""Security master from EODHD symbol lists (active and delisted), and a counts-only survivorship probe.

Fetches names and codes only: no prices, no returns. Four calls in all (US and LSE, active and delisted).
Writes data/resolver/eodhd_{US,LSE}_{active,delisted}.csv and data/resolver/survivorship_probe.md.

The probe asks: of the party names the existing map left unresolved, and that the resolver classes as
companies, how many match (normalised exactly) a company that EODHD lists as delisted but EDGAR's current
company list does not carry? Those are litigants that were listed and have since gone, which Earth and
Moon could not see.

Run: EODHD_API_KEY=... python scripts/security_master.py
"""
from __future__ import annotations

import datetime as dt
import io
import os
import sys
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rulings_common import ROOT, log  # noqa: E402
from resolver import edgar_index, kind_of, normalise_v2  # noqa: E402

OUT = ROOT / "data" / "resolver"
ADATA = ROOT / "data" / "appeals"
BASE = "https://eodhd.com/api/exchange-symbol-list/{ex}"


def fetch(ex: str, delisted: bool, key: str) -> pd.DataFrame:
    path = OUT / f"eodhd_{ex}_{'delisted' if delisted else 'active'}.csv"
    if path.exists():
        return pd.read_csv(path, dtype=str)
    params = {"api_token": key, "fmt": "csv"}
    if delisted:
        params["delisted"] = "1"
    r = requests.get(BASE.format(ex=ex), params=params, timeout=120)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text), dtype=str)
    df.to_csv(path, index=False)
    log(f"EODHD {ex} {'delisted' if delisted else 'active'}: {len(df)} rows; types {df['Type'].value_counts().head(5).to_dict() if 'Type' in df else 'n/a'}")
    return df


def main() -> None:
    key = os.environ.get("EODHD_API_KEY", "")
    if not key:
        sys.exit("EODHD_API_KEY is not set: add it as a repository secret and re-run")
    OUT.mkdir(parents=True, exist_ok=True)
    lists = {(ex, d): fetch(ex, d, key) for ex in ("US", "LSE") for d in (False, True)}

    us_del = lists[("US", True)]
    us_del = us_del[us_del.get("Type", pd.Series(dtype=str)).fillna("").str.contains("Common Stock", case=False)]
    edgar = edgar_index()
    del_index: dict[str, dict] = {}
    for r in us_del.itertuples():
        k = normalise_v2(r.Name)
        if k and k not in edgar and k not in del_index:
            del_index[k] = dict(code=r.Code, name=r.Name, exchange=getattr(r, "Exchange", None), isin=getattr(r, "Isin", None))

    p = pd.read_csv(ADATA / "party_map.csv", dtype=str)
    u = pd.read_csv(ADATA / "universe.csv", dtype={"docket": str})
    p["ruling"] = p["ruling"].astype(int)
    p = p.merge(u[["court", "date"]], left_on="ruling", right_index=True, how="left")
    unres = p[p["basis"].str.startswith("unresolved")].copy()
    unres["kind"] = unres["name"].map(kind_of)
    co = unres[unres["kind"] == "company"].copy()
    co["delisted_match"] = co["name"].map(lambda n: del_index.get(normalise_v2(n), {}).get("code"))
    hit = co[co["delisted_match"].notna()]
    hit.to_csv(OUT / "survivorship_matches.csv", index=False)

    lines = [
        "# Survivorship probe: counts only (no prices fetched)",
        "",
        f"Run {dt.datetime.utcnow():%Y-%m-%d %H:%M} UTC.",
        "",
        "| EODHD list | Rows |", "| --- | --- |",
        *[f"| {ex} {'delisted' if d else 'active'} | {len(df)} |" for (ex, d), df in lists.items()],
        "",
        f"US delisted common stocks whose normalised name is not in EDGAR's current list: {len(del_index)}.",
        "",
        f"Unresolved company sides in the Earth universe: {len(co)} ({co['name'].nunique()} distinct names).",
        f"Of these, matched by exact normalised name to a delisted US common stock: {len(hit)} sides, "
        f"{hit['name'].nunique()} names, {hit['ruling'].nunique()} rulings ({', '.join(f'{c} {n}' for c, n in hit['court'].value_counts().items())}).",
        "",
        "Most frequent: " + "; ".join(f"{n} ({c})" for n, c in hit["name"].value_counts().head(20).items()),
        "",
        "Reading: a name match to a delisted line is a candidate only. Ticker reuse and listing dates are checked in",
        "the specification before any price is used; this probe only sizes the gap.",
    ]
    (OUT / "survivorship_probe.md").write_text("\n".join(lines) + "\n")
    log("\n".join(lines))


if __name__ == "__main__":
    main()
