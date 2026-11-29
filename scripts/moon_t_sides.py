"""Moon-T eligible sides (draft rules 1 to 7): builds data/moon_t/sides.csv from the resolver, ITC and EU outputs,
with each issuer's lines in rule 7 order (home-market primary listing first, then the US line). Names, codes and
dates only: no price and no return is read.

Steps, each writing under data/moon_t/ (summaries) or data/resolver/ (EODHD symbol lists):
  1. EODHD symbol lists for every rule 8a exchange and for INDX (cached; US and LSE are already present).
  2. Benchmark code check: every rule 8a fund and index code is looked up in those lists (bench_check.md).
  3. Sides: one row per (decision, side, named party, link), tier per rule 4, lines joined by ISIN (sides.csv,
     sides_summary.md). EU judgments are pooled under rule 2b (operator decision, 29 November 2026).

Run: EODHD_API_KEY=... python scripts/moon_t_sides.py      (RULINGS_SELFTEST=1 skips the network and checks the logic)
"""
from __future__ import annotations

import io
import os
import sys
import time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from appeals_common import ROOT, SELFTEST, edgar_tickers, log  # noqa: E402,F401
from moon_t import BENCH  # noqa: E402

RES, ITC, EU = ROOT / "data" / "resolver", ROOT / "data" / "itc", ROOT / "data" / "eu"
OUT = ROOT / "data" / "moon_t"
EXCHANGES = list(BENCH) + ["INDX"]
# ISIN country prefix -> preferred home exchanges (rule 7: home-market primary listing)
HOME = {"GB": ["LSE"], "JE": ["LSE"], "GG": ["LSE"], "IM": ["LSE"], "IE": ["LSE"], "DE": ["XETRA"], "FR": ["PA"],
        "NL": ["AS"], "CH": ["SW"], "KR": ["KO", "KQ"], "JP": ["TSE"], "HK": ["HK"], "TW": ["TW"],
        "CN": ["SHG", "SHE"], "KY": ["HK"], "BM": ["HK"]}
STOCK = ("common stock", "preferred stock", "")


# ----------------------------------------------------------------------------- 1. symbol lists

def symbol_list(ex: str) -> pd.DataFrame:
    frames = []
    for state in ("active", "delisted"):
        f = RES / f"eodhd_{ex}_{state}.csv"
        if not f.exists() and not SELFTEST:
            key = os.environ.get("EODHD_API_KEY", "")
            if not key:
                log(f"EODHD_API_KEY is not set: list {ex} {state} skipped")
                continue
            params = {"api_token": key, "fmt": "csv", **({"delisted": "1"} if state == "delisted" else {})}
            for attempt in range(3):
                try:
                    r = requests.get(f"https://eodhd.com/api/exchange-symbol-list/{ex}", params=params, timeout=120)
                    r.raise_for_status()
                    pd.read_csv(io.StringIO(r.text), dtype=str).to_csv(f, index=False)
                    break
                except Exception as exc:  # noqa: BLE001
                    log(f"EODHD list {ex} {state} attempt {attempt}: {str(exc)[:80]}")
                    time.sleep(5 * (attempt + 1))
        if f.exists():
            d = pd.read_csv(f, dtype=str, keep_default_na=False)
            d["state"] = state
            d["list_exchange"] = ex
            frames.append(d)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["Code", "Name", "Isin", "Type", "state", "list_exchange"])


# ----------------------------------------------------------------------------- 2. benchmark codes

def bench_check(lists: dict[str, pd.DataFrame]) -> list[str]:
    L = ["# Moon-T rule 8a benchmark codes against EODHD symbol lists (names only)\n\n",
         "| Market | Role | Code | Found | EODHD name | Type |\n|---|---|---|---|---|---|\n"]
    for ex, (fund, index) in BENCH.items():
        for role, code in (("fund", fund), ("index", index)):
            c, e = code.rsplit(".", 1)
            d = lists.get(e, pd.DataFrame())
            hit = d[d["Code"] == c] if len(d) else d
            if len(hit):
                h = hit.iloc[0]
                L.append(f"| {ex} | {role} | `{code}` | yes ({h['state']}) | {h.get('Name', '')} | {h.get('Type', '')} |\n")
            else:
                L.append(f"| {ex} | {role} | `{code}` | **no** | | |\n")
    return L


# ----------------------------------------------------------------------------- 3. sides

def line_book(lists: dict[str, pd.DataFrame]) -> tuple[dict, dict]:
    """(exchange, code) -> ISIN, and ISIN -> [(exchange, code)] over stock lines on rule 8a exchanges."""
    by_line, by_isin = {}, {}
    for ex, d in lists.items():
        if ex == "INDX" or d.empty:
            continue
        d = d[d["Type"].str.lower().isin(STOCK)] if "Type" in d else d
        for code, isin, state in zip(d["Code"], d.get("Isin", ""), d["state"]):
            if not isin:
                continue
            by_line.setdefault((ex, code), isin)
            lst = by_isin.setdefault(isin, [])
            if (ex, code) not in lst:
                lst.append((ex, code))
    return by_line, by_isin


def lines_for(ex: str, code: str, by_line: dict, by_isin: dict) -> tuple[str, str]:
    """Rule 7 order: home-market primary first (by ISIN country), then the US line. Returns (lines, issuer)."""
    isin = by_line.get((ex, code), "")
    out = []
    if isin:
        same = by_isin.get(isin, [])
        for home in HOME.get(isin[:2], []):
            out += [f"{e}:{c}" for e, c in same if e == home]
        out += [f"{e}:{c}" for e, c in same if e == "US"]
    if f"{ex}:{code}" not in out:
        out.insert(0 if ex != "US" else len(out), f"{ex}:{code}")
    seen = []
    for x in out:
        if x not in seen:
            seen.append(x)
    return ";".join(seen), isin or f"{ex}:{code}"


def build(lists: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    by_line, by_isin = line_book(lists)
    tick = edgar_tickers()
    cik_of = {str(t): str(int(c)) for t, c in zip(tick["ticker"], tick["cik"])} if len(tick) else {}
    rows, notes = [], {}

    def add(source, forum, ruling, inv, date, side, name, tier, ex, code, link_dated=True, cik=""):
        if not isinstance(code, str) or not code or code.lower() == "nan":
            notes[f"{source}: no line code"] = notes.get(f"{source}: no line code", 0) + 1
            return
        ln, issuer = lines_for(ex, code, by_line, by_isin)
        rows.append(dict(source=source, forum=forum, ruling=str(ruling), inv=inv, date=str(date)[:10], side=side, name=name,
                         tier=tier, issuer=issuer, lines=ln, cik=cik or (cik_of.get(code, "") if ex == "US" else ""),
                         fallback_lines="", fallback_issuer="", fallback_cik="", link_dated=str(bool(link_dated))))

    # appellate: GLEIF and direct name matches (rule 4, B2 and direct)
    r = pd.read_csv(RES / "resolved_sides.csv", dtype=str, keep_default_na=False)
    for x in r.itertuples(index=False):
        cik = x.cik.split(".")[0] if x.cik else ""
        if x.tier == "G" and x.in_force_on_ruling_date == "True":
            add("GLEIF parent", x.court, x.ruling, "", x.date, x.side, x.name, "B2", "US", x.ticker, bool(x.relationship_start), cik)
        elif x.tier in ("N", "G-self"):
            add("direct name match" if x.tier == "N" else "GLEIF self", x.court, x.ruling, "", x.date, x.side, x.name, "direct", "US", x.ticker, True, cik)
    # appellate: delisted lines trading on the ruling date (rule 16a)
    s = pd.read_csv(RES / "survivorship_matches.csv", dtype=str, keep_default_na=False)
    ld = pd.read_csv(RES / "listing_dates.csv", dtype=str, keep_default_na=False).set_index("ticker")
    for x in s.itertuples(index=False):
        t = x.delisted_match
        if t in ld.index and ld.at[t, "status"] == "ok" and ld.at[t, "first_date"] <= x.date <= ld.at[t, "last_date"]:
            add("delisted line", x.court, x.ruling, "", x.date, x.side, x.name, "direct", "US", t)
        else:
            notes["delisted line: not trading on the ruling date"] = notes.get("delisted line: not trading on the ruling date", 0) + 1
    # appellate: acquirers (Wikidata, proposed tier B3) and overseas lines (OpenFIGI)
    starts = {(a, b, c): d for a, b, c, d in zip(r["ruling"], r["side"], r["name"], r["relationship_start"])}
    p = pd.read_csv(RES / "parents_extra.csv", dtype=str, keep_default_na=False)
    for x in p[p["valid"] == "True"].itertuples(index=False):
        if x.part == "acquirer":
            add("acquirer (Wikidata)", x.court, x.ruling, "", x.date, x.side, x.name, "B3", "US", x.ticker)
        elif x.via == "parent not US-listed":
            add("overseas parent line (OpenFIGI)", x.court, x.ruling, "", x.date, x.side, x.name, "B2", "US", x.ticker,
                bool(starts.get((x.ruling, x.side, x.name))))
        else:
            add("overseas own line (OpenFIGI)", x.court, x.ruling, "", x.date, x.side, x.name, "direct", "US", x.ticker)
    # appellate: AI coders, both agreeing (rule 4, C)
    t = pd.read_csv(RES / "tier_c_links.csv", dtype=str, keep_default_na=False)
    for x in t[t["accepted"] != ""].itertuples(index=False):
        add("AI coders (tier C)", x.court, x.ruling, "", x.date, x.side, x.name, "C", "US", x.accepted)
    # ITC Section 337 merits events (rule 2a). GLEIF start dates for tier G come from scripts/itc_gleif_dates.py
    # (the probe used them but did not record them); a G link is dated only if its start is on or before the date.
    i = pd.read_csv(ITC / "parties_resolved.csv", dtype=str, keep_default_na=False)
    gd = ITC / "gleif_link_dates.csv"
    dated = {}
    if gd.exists():
        d = pd.read_csv(gd, dtype=str, keep_default_na=False)
        dated = {(a, b, c, e): f == "True" for a, b, c, e, f in zip(d["inv"], d["kind"], d["role"], d["name"], d["in_force"])}
    for x in i[i["tier"] != ""].itertuples(index=False):
        if x.exchange not in BENCH:
            notes[f"ITC: exchange without a benchmark ({x.exchange})"] = notes.get(f"ITC: exchange without a benchmark ({x.exchange})", 0) + 1
            continue
        add("ITC " + ("direct" if x.tier == "N" else "GLEIF parent"), "itc_" + x.kind.lower(), f"{x.inv}:{x.kind}", x.inv, x.date,
            x.role, x.name, "direct" if x.tier == "N" else "B2", x.exchange, x.code,
            x.tier == "N" or dated.get((x.inv, x.kind, x.role, x.name), False))
    # EU judgments (rule 2b, pooled from 29 November 2026); GLEIF links dated as for the ITC
    if (EU / "parties_resolved.csv").exists():
        e = pd.read_csv(EU / "parties_resolved.csv", dtype=str, keep_default_na=False)
        ed = EU / "gleif_link_dates.csv"
        edated = {}
        if ed.exists():
            d = pd.read_csv(ed, dtype=str, keep_default_na=False)
            edated = {(a, b): f == "True" for a, b, f in zip(d["celex"], d["name"], d["in_force"])}
        for x in e[e["tier"] != ""].itertuples(index=False):
            if x.exchange not in BENCH:
                k = f"EU: exchange without a benchmark ({x.exchange})"
                notes[k] = notes.get(k, 0) + 1
                continue
            add("EU " + ("direct" if x.tier == "N" else "GLEIF parent"), "eu", x.celex, "", x.date, "party", x.name,
                "direct" if x.tier == "N" else "B2", x.exchange, x.code, x.tier == "N" or edated.get((x.celex, x.name), False))
    sides = pd.DataFrame(rows)
    # PTAB final written decisions (rule 2), resolved by scripts/moon_t_ptab.py once the USPTO key is in place
    pt = OUT / "ptab_sides.csv"
    if pt.exists():
        p = pd.read_csv(pt, dtype=str, keep_default_na=False)
        p["source"] = "PTAB " + p["tier"].map({"B1": "Exhibit 21 parent", "B2": "GLEIF parent"}).fillna(p["tier"])
        sides = pd.concat([sides, p[sides.columns]], ignore_index=True)
    else:
        notes["PTAB: data/moon_t/ptab_sides.csv absent (USPTO key pending)"] = 1
    return sides, [f"{k} ({v})" for k, v in notes.items()]


def summary(sides: pd.DataFrame, notes: list[str]) -> list[str]:
    home = sides["lines"].str.split(";").str[0].str.split(":").str[0]
    L = ["# Moon-T eligible sides (counts only; no prices)\n\n",
         f"Rows: {len(sides)}; distinct issuers: {sides['issuer'].nunique()}; distinct (issuer, decision date): "
         f"{sides[['issuer', 'date']].drop_duplicates().shape[0]}.\n\n",
         "| Source | Rows |\n|---|---|\n" + "".join(f"| {k} | {v} |\n" for k, v in sides["source"].value_counts().items()),
         "\n| Forum | Rows | On or after 2023-01-01 |\n|---|---|---|\n"
         + "".join(f"| {k} | {len(g)} | {(g['date'] >= '2023-01-01').sum()} |\n" for k, g in sides.groupby("forum")),
         "\n| Tier | Rows |\n|---|---|\n" + "".join(f"| {k} | {v} |\n" for k, v in sides["tier"].value_counts().items()),
         "\n| First line's exchange (rule 7 choice before history checks) | Rows |\n|---|---|\n"
         + "".join(f"| {k} | {v} |\n" for k, v in home.value_counts().items()),
         f"\nUS lines given a home-market line by ISIN: {int(((home != 'US') & sides['lines'].str.contains('US:')).sum())}. "
         f"Rows with a GLEIF link but no start date (excluded from the confirmatory sample): {(sides['link_dated'] == 'False').sum()}.\n\n",
         "Not added: " + ("; ".join(notes) or "none") + ".\n\n",
         f"PTAB rows: {(sides['forum'] == 'ptab').sum()}.\n"]
    return L


def main() -> None:
    lists = {ex: symbol_list(ex) for ex in EXCHANGES}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "bench_check.md").write_text("".join(bench_check(lists)))
    sides, notes = build(lists)
    sides.drop(columns="source").to_csv(OUT / "sides.csv", index=False)
    sides.to_csv(OUT / "sides_with_source.csv", index=False)
    (OUT / "sides_summary.md").write_text("".join(summary(sides, notes)))
    log(f"sides: {len(sides)} rows, {sides['issuer'].nunique()} issuers")


if __name__ == "__main__":
    main()
