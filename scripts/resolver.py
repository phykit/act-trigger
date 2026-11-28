"""Entity resolver: match each litigating party to its listed holding company (counts-only probe stage).

Purpose. Earth and Moon matched parties by exact name against EDGAR's current company list, with an
Exhibit 21 full-text search for parents. Subsidiaries whose names differ from the listed parent (Google LLC,
Mylan Pharmaceuticals Inc., Hospira, Inc.) were left unresolved. This module adds two tiers and reports
how many more listed sides and rulings they yield. It fetches no prices and computes no returns.

Tiers, applied in order to each side the existing party map left unresolved:
  N   normalisation v2: apostrophes, "d/b/a" and "f/k/a" aliases, trailing descriptors; exact match to EDGAR.
  G   GLEIF Level 2: the entity's LEI by legal name, then its ultimate (else direct) accounting consolidating
      parent, matched to EDGAR by normalised name. The relationship's start date is recorded so that a later
      specification can keep only links in force on the ruling date.
Later tiers (not in this file yet): A, court disclosures (Federal Circuit certificate of interest, Supreme
Court Rule 29.6 statement, PTAB mandatory notices); C, two blind AI coders for what is left.

Run:  python scripts/resolver.py probe
Self-test (no network, writes only to RULINGS_SCRATCH):  RULINGS_SELFTEST=1 RULINGS_SCRATCH=/tmp/rs python scripts/resolver.py probe
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rulings_common import ROOT, SELFTEST, log  # noqa: E402
from appeals_common import GOV_EXACT, GOV_WORDS, normalise  # noqa: E402

RDATA = (Path(os.environ.get("RULINGS_SCRATCH", "/tmp/resolver_selftest")) if SELFTEST else ROOT / "data" / "resolver")
ADATA = ROOT / "data" / "appeals"
GLEIF = "https://api.gleif.org/api/v1"
UA = {"User-Agent": "act-trigger research scripts (https://github.com/phykit/act-trigger)",
      "Accept": "application/vnd.api+json"}
GLEIF_GAP = 1.05          # seconds between calls: GLEIF asks for no more than 60 a minute
MAX_SECONDS = float(os.environ.get("RESOLVER_MAX_SECONDS", 4.5 * 3600))

CORP = re.compile(
    r"\b(INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|LLC|L L C|LTD|LIMITED|LP|L P|LLP|PLC|AG|SA|S A|SE|NV|N V|BV|B V|"
    r"GMBH|KG|KGAA|AB|AS|ASA|OY|OYJ|SPA|S P A|SRL|SAS|KK|K K|PTY|PTE|BHD|HOLDINGS?|GROUP|TECHNOLOGIES|TECHNOLOGY|"
    r"LABORATORIES|LABS|PHARMACEUTICALS?|PHARMA|SYSTEMS|INDUSTRIES|ELECTRONICS|COMMUNICATIONS|NETWORKS|BANK|"
    r"PARTNERS|VENTURES|ENTERPRISES|INTERNATIONAL|AMERICA|USA|NORTH AMERICA|TELEFONAKTIEBOLAGET|AKTIENGESELLSCHAFT)\b")
STRONG = re.compile(r"\b(INC|INCORPORATED|CORP|CORPORATION|COMPANY|LLC|L L C|LTD|LIMITED|LP|L P|LLP|PLC|AG|SA|S A|A S|NV|N V|BV|B V|GMBH|"
                    r"NATIONAL ASSOCIATION|"
                    r"KGAA|ASA|OYJ|SPA|S P A|KK|K K|PTY|PTE|BHD|TELEFONAKTIEBOLAGET|AKTIENGESELLSCHAFT)\b")
PERSON = re.compile(r"^[A-Z][A-Z'\-]+(\s+[A-Z]\.?)?(\s+[A-Z][A-Z'\-]+){1,2}(\s+(JR|SR|II|III|IV))?$")


# ----------------------------------------------------------------------------- names

def normalise_v2(name: str) -> str:
    """normalise() after removing apostrophes (Dr. Reddy's -> DR REDDYS) and alias tails (d/b/a, f/k/a)."""
    s = str(name)
    s = re.split(r"(?i)\b(d/?b/?a|f/?k/?a|a/?k/?a|doing business as|formerly known as)\b", s)[0]
    s = s.replace("’", "'").replace("'", "")
    return normalise(s)


def kind_of(name: str) -> str:
    """company | government | person | other, for a raw party name."""
    up = re.sub(r"[^A-Z0-9 '\-.,&]", " ", str(name).upper())
    flat = re.sub(r"[.,]", " ", up)
    key = normalise(name)
    if STRONG.search(flat):
        return "company"
    if key in GOV_EXACT or key.startswith("UNITED STATES") or re.search(GOV_WORDS, key) \
            or re.search(r"\b(BOARD|OFFICE|BUREAU|SERVICE|PROTECTION|PATENT AND TRADEMARK|CUSTOMS|UNIVERSITY|INSTITUTE OF)\b", key):
        return "government"
    if CORP.search(flat):
        return "company"
    if PERSON.match(re.sub(r"\s+", " ", up.replace(",", "")).strip()):
        return "person"
    return "other"


# ----------------------------------------------------------------------------- EDGAR index

def edgar_index() -> dict[str, dict]:
    if SELFTEST:
        rows = [("0000001652", "GOOGL", "Alphabet Inc."), ("0001792044", "VTRS", "Viatris Inc"),
                ("0001135951", "RDY", "DR REDDYS LABORATORIES LTD"), ("0000078003", "PFE", "PFIZER INC")]
        tick = pd.DataFrame(rows, columns=["cik", "ticker", "title"])
    else:
        tick = pd.read_csv(ADATA / "edgar_company_tickers.csv", dtype=str)
    out: dict[str, dict] = {}
    for r in tick.itertuples():
        for key in {normalise(r.title), normalise_v2(r.title)}:
            if key and key not in out:
                out[key] = dict(cik=r.cik, ticker=r.ticker, title=r.title)
    return out


# ----------------------------------------------------------------------------- GLEIF

class Gleif:
    """Cached, rate-limited GLEIF client. Every response, including failures, is cached by URL."""

    def __init__(self, cache_path: Path):
        self.path = cache_path
        self.cache: dict[str, dict] = json.loads(cache_path.read_text()) if cache_path.exists() else {}
        self.last = 0.0
        self.calls = 0
        self.status: Counter = Counter()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.cache))

    def get(self, path: str, params: dict | None = None) -> dict:
        key = path + ("?" + "&".join(f"{k}={v}" for k, v in sorted(params.items())) if params else "")
        if key in self.cache:
            return self.cache[key]
        if SELFTEST:
            out = _stub(path, params or {})
        else:
            for attempt in range(4):
                wait = GLEIF_GAP - (time.time() - self.last)
                if wait > 0:
                    time.sleep(wait)
                self.last = time.time()
                try:
                    r = requests.get(GLEIF + path, params=params, headers=UA, timeout=60)
                except requests.RequestException as exc:
                    out = dict(status=-1, error=str(exc)[:120])
                    time.sleep(5 * (attempt + 1))
                    continue
                self.calls += 1
                if r.status_code == 429 or r.status_code >= 500:
                    time.sleep(int(r.headers.get("Retry-After", 10 * (attempt + 1))))
                    out = dict(status=r.status_code)
                    continue
                out = dict(status=r.status_code, body=r.json() if r.status_code == 200 else None)
                break
        self.status[out.get("status")] += 1
        self.cache[key] = out
        if len(self.cache) % 200 == 0:
            self.save()
        return out


def _stub(path: str, params: dict) -> dict:
    """Synthetic GLEIF for the self-test: Google LLC -> Alphabet Inc.; Mylan Pharmaceuticals -> Viatris; Acme Widgets has no LEI."""
    rec = {"GOOGLE LLC": ("L1", "Google LLC", "P1", "Alphabet Inc.", "2015-10-02"),
           "MYLAN PHARMACEUTICALS INC.": ("L2", "Mylan Pharmaceuticals Inc.", "P2", "Viatris Inc.", "2020-11-16")}
    if path == "/lei-records":
        q = params.get("filter[fulltext]", "").upper()
        hits = [dict(id=v[0], attributes=dict(entity=dict(legalName=dict(name=v[1]), otherNames=[], jurisdiction="US-DE")))
                for k, v in rec.items() if k == q]
        return dict(status=200, body=dict(data=hits))
    m = re.match(r"/lei-records/(\w+)/(ultimate|direct)-parent(-relationship)?$", path)
    if m:
        v = next((v for v in rec.values() if v[0] == m.group(1)), None)
        if v is None:
            return dict(status=404, body=None)
        if m.group(3):
            return dict(status=200, body=dict(data=dict(attributes=dict(relationship=dict(
                periods=[dict(startDate=v[4] + "T00:00:00Z", type="RELATIONSHIP_PERIOD")])))))
        return dict(status=200, body=dict(data=dict(id=v[2], attributes=dict(entity=dict(legalName=dict(name=v[3]))))))
    return dict(status=404, body=None)


def _names(rec: dict) -> list[str]:
    ent = rec.get("attributes", {}).get("entity", {})
    out = [ent.get("legalName", {}).get("name", "")]
    out += [n.get("name", "") for n in ent.get("otherNames", []) or []]
    out += [n.get("name", "") for n in ent.get("transliteratedOtherNames", []) or []]
    return [n for n in out if n]


def gleif_entity(g: Gleif, name: str) -> dict | None:
    """The LEI record whose legal or other name normalises to the same key as `name`; None if no single match."""
    target = normalise_v2(name)
    if not target:
        return None
    res = g.get("/lei-records", {"filter[fulltext]": name.strip(), "page[size]": "10"})
    data = (res.get("body") or {}).get("data") or []
    hits = [d for d in data if any(normalise_v2(n) == target for n in _names(d))]
    lei = {d["id"] for d in hits}
    if len(lei) != 1:
        return dict(status="ambiguous", n=len(lei)) if len(lei) > 1 else None
    d = hits[0]
    return dict(status="found", lei=d["id"], legal_name=_names(d)[0],
                jurisdiction=d.get("attributes", {}).get("entity", {}).get("jurisdiction"))


def gleif_parent(g: Gleif, lei: str) -> dict | None:
    """Ultimate accounting consolidating parent, else direct; with the relationship's earliest start date."""
    for level in ("ultimate", "direct"):
        res = g.get(f"/lei-records/{lei}/{level}-parent")
        if res.get("status") != 200 or not res.get("body"):
            continue
        d = res["body"].get("data") or {}
        if not d:
            continue
        rel = g.get(f"/lei-records/{lei}/{level}-parent-relationship")
        start = None
        try:
            periods = rel["body"]["data"]["attributes"]["relationship"]["periods"]
            starts = [p.get("startDate") for p in periods if p.get("startDate")]
            start = min(starts)[:10] if starts else None
        except (KeyError, TypeError):
            pass
        return dict(level=level, lei=d.get("id"), name=_names(d)[0] if _names(d) else None, start=start)
    return None


# ----------------------------------------------------------------------------- probe

def load_sides() -> tuple[pd.DataFrame, pd.DataFrame]:
    if SELFTEST:
        u = pd.DataFrame(dict(court=["cafc", "cafc", "scotus", "cafc", "cafc"],
                              date=["2016-03-01", "2021-05-04", "2019-06-10", "2014-01-02", "2017-08-08"]))
        p = pd.DataFrame(dict(ruling=[0, 1, 2, 3, 4, 4], side=["a", "a", "b", "a", "a", "b"],
                              name=["Google LLC", "Mylan Pharmaceuticals Inc.", "Robert A. McDonald",
                                    "Dr. Reddy's Laboratories, Ltd.", "Acme Widgets LLC", "Pfizer Inc."],
                              basis=["unresolved (none)"] * 5 + ["listed"], ticker=[None] * 5 + ["PFE"]))
        return u, p
    u = pd.read_csv(ADATA / "universe.csv", dtype={"docket": str})
    p = pd.read_csv(ADATA / "party_map.csv", dtype=str)
    p["ruling"] = p["ruling"].astype(int)
    return u, p


def probe() -> dict:
    t0 = time.time()
    RDATA.mkdir(parents=True, exist_ok=True)
    u, p = load_sides()
    idx = edgar_index()
    g = Gleif(RDATA / "gleif_cache.json")
    p = p.merge(u[["court", "date"]], left_on="ruling", right_index=True, how="left")
    unres = p[p["basis"].str.startswith("unresolved")].copy()
    unres["kind"] = unres["name"].map(kind_of)

    names = sorted(unres.loc[unres["kind"] == "company", "name"].unique())
    log(f"resolver probe: {len(unres)} unresolved sides, {len(names)} distinct company names")
    by_name: dict[str, dict] = {}
    stopped = False
    for k, name in enumerate(names):
        key = normalise_v2(name)
        hit = idx.get(key)
        if hit:
            by_name[name] = dict(tier="N", ticker=hit["ticker"], cik=hit["cik"], parent=hit["title"], parent_lei=None, start=None)
            continue
        if time.time() - t0 > MAX_SECONDS:
            stopped = True
            by_name[name] = dict(tier="not reached")
            continue
        ent = gleif_entity(g, name)
        if ent is None or ent.get("status") != "found":
            by_name[name] = dict(tier="no LEI" if ent is None else "LEI ambiguous")
            continue
        own = idx.get(normalise_v2(ent["legal_name"]))
        par = gleif_parent(g, ent["lei"])
        if par and par.get("name"):
            ph = idx.get(normalise_v2(par["name"]))
            if ph:
                by_name[name] = dict(tier="G", ticker=ph["ticker"], cik=ph["cik"], parent=par["name"], parent_lei=par["lei"],
                                     start=par["start"], level=par["level"], lei=ent["lei"])
                continue
            if own:
                by_name[name] = dict(tier="G-self", ticker=own["ticker"], cik=own["cik"], parent=own["title"], parent_lei=ent["lei"], start=None, lei=ent["lei"])
                continue
            by_name[name] = dict(tier="parent not US-listed", parent=par["name"], parent_lei=par["lei"], start=par["start"], lei=ent["lei"])
            continue
        if own:
            by_name[name] = dict(tier="G-self", ticker=own["ticker"], cik=own["cik"], parent=own["title"], parent_lei=ent["lei"], start=None, lei=ent["lei"])
        else:
            by_name[name] = dict(tier="LEI, no parent, not US-listed", lei=ent["lei"])
        if k % 100 == 0:
            log(f"resolver probe: {k} of {len(names)} names; GLEIF calls {g.calls}; {dict(g.status)}")
    g.save()

    rows = []
    for r in unres.itertuples():
        info = by_name.get(r.name, {}) if r.kind == "company" else {}
        tier = info.get("tier", r.kind if r.kind != "company" else "no LEI")
        start = info.get("start")
        pit = None
        if start and isinstance(r.date, str):
            pit = start <= r.date[:10]
        rows.append(dict(ruling=r.ruling, court=r.court, date=r.date, side=r.side, name=r.name, kind=r.kind, tier=tier,
                         ticker=info.get("ticker"), cik=info.get("cik"), parent=info.get("parent"),
                         parent_lei=info.get("parent_lei"), relationship_start=start, in_force_on_ruling_date=pit))
    out = pd.DataFrame(rows)
    out.to_csv(RDATA / "resolved_sides.csv", index=False)
    summary = summarise(p, out, g, stopped)
    (RDATA / "probe_summary.md").write_text(summary["text"])
    log(summary["text"])
    return summary


def summarise(p: pd.DataFrame, out: pd.DataFrame, g: Gleif, stopped: bool) -> dict:
    base = p[p["basis"].isin(["listed", "ex21 parent"])]
    new = out[out["ticker"].notna()]
    new_pit = new[(new["tier"] == "N") | (new["tier"] == "G-self") | (new["in_force_on_ruling_date"] == True)]  # noqa: E712
    base_rulings = set(base["ruling"])
    lines = [
        "# Resolver probe: counts only (no prices fetched)",
        "",
        f"Run {dt.datetime.utcnow():%Y-%m-%d %H:%M} UTC. GLEIF calls this run: {g.calls}; responses by status: {dict(g.status)}."
        + (" Stopped at the time limit; rerun to continue from the cache." if stopped else ""),
        "",
        "## Unresolved sides in the existing party map, by kind",
        "",
        "| Kind | Sides |", "| --- | --- |",
        *[f"| {k} | {v} |" for k, v in out["kind"].value_counts().items()],
        "",
        "## Company sides, by resolver tier",
        "",
        "| Tier | Sides | Distinct names |", "| --- | --- | --- |",
        *[f"| {t} | {n} | {out[(out['kind'] == 'company') & (out['tier'] == t)]['name'].nunique()} |"
          for t, n in out[out["kind"] == "company"]["tier"].value_counts().items()],
        "",
        "## What the resolver adds",
        "",
        "| Measure | Existing map (listed + Exhibit 21) | Added by resolver | Added, link in force on the ruling date |",
        "| --- | --- | --- | --- |",
        f"| Listed sides | {len(base)} | {len(new)} | {len(new_pit)} |",
        f"| Rulings with at least one listed side | {len(base_rulings)} | {len(set(new['ruling']) - base_rulings)} new | {len(set(new_pit['ruling']) - base_rulings)} new |",
        f"| Distinct tickers | {base['ticker'].nunique()} | {new['ticker'].nunique()} | {new_pit['ticker'].nunique()} |",
        "",
        "By court (added sides, link in force): " + ", ".join(f"{c} {n}" for c, n in new_pit["court"].value_counts().items()),
        "",
        "Most frequent added parents: " + "; ".join(f"{t} ({n})" for t, n in new_pit["ticker"].value_counts().head(15).items()),
        "",
        "Reading: these are candidate events, not reacting events. Earth reacted on about 6% of matched events, and the",
        "Moon-T design requires the projected count of material, reacting events to reach the size the power analysis needs.",
    ]
    return dict(text="\n".join(lines) + "\n", added=len(new), added_pit=len(new_pit))


def selftest() -> None:
    s = probe()
    df = pd.read_csv(RDATA / "resolved_sides.csv")
    t = dict(zip(df["name"], df["tier"]))
    assert t["Google LLC"] == "G", t
    assert t["Mylan Pharmaceuticals Inc."] == "G", t
    assert t["Dr. Reddy's Laboratories, Ltd."] == "N", t
    assert t["Robert A. McDonald"] == "person", t
    assert t["Acme Widgets LLC"] == "no LEI", t
    pit = dict(zip(df["name"], df["in_force_on_ruling_date"]))
    assert pit["Google LLC"] == True and pit["Mylan Pharmaceuticals Inc."] == True, pit  # noqa: E712
    assert kind_of("Merit Systems Protection Board") == "government"
    assert kind_of("Telefonaktiebolaget LM Ericsson") == "company"
    assert normalise_v2("Dr. Reddy's Laboratories, Ltd.") == normalise_v2("DR REDDYS LABORATORIES LTD")
    assert s["added"] == 3 and s["added_pit"] == 3, s
    print("resolver self-test: 10 of 10 checks passed")


if __name__ == "__main__":
    if SELFTEST:
        selftest()
    elif len(sys.argv) > 1 and sys.argv[1] == "probe":
        probe()
    else:
        print(__doc__)
