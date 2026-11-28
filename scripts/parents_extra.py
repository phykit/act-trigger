"""Two further parent tiers, counts only (no prices).

Part 1, acquirers (rule 16a). Delisted matches whose ruling falls AFTER the line's last trading date belong to the
acquirer. Wikidata supplies the acquirer (P127 owned by, P1366 replaced by, P749 parent organisation); the acquirer
is kept only if it is US-listed (EDGAR current list or an EODHD US line) and its own trading window covers the ruling
date. The EODHD last trading date of the target is the proxy for completion of the acquisition.

Part 2, overseas listings. Sides whose GLEIF parent is not in EDGAR, and sides with an LEI but no parent and no US
listing, are searched in OpenFIGI (US composite, common stock or depositary receipt). A hit counts only if its
normalised name equals the queried name and EODHD shows that US line trading on the ruling date.

EODHD history is read for first and last dates only; prices are discarded in memory and nothing price-derived is
written. Output: data/resolver/parents_extra.csv and parents_extra_summary.md.
"""
from __future__ import annotations

import json, os, re, sys, time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from appeals_common import normalise  # noqa: E402

OUT = Path("data/resolver")
UA = {"User-Agent": "act-trigger research"}
EOD_KEY = os.environ.get("EODHD_API_KEY", "")
FIGI_KEY = os.environ.get("OPENFIGI_API_KEY", "")
CACHE = OUT / "parents_extra_cache.json"
MAX_SECONDS = float(os.environ.get("PARENTS_MAX_SECONDS", 2.5 * 3600))
T0 = time.time()
cache: dict = json.loads(CACHE.read_text()) if CACHE.exists() else {}
status: dict = {}


def save():
    CACHE.write_text(json.dumps(cache))


def get(url, params=None, headers=None, method="GET", body=None, gap=0.0, tag="x"):
    key = f"{method} {url} {json.dumps(params, sort_keys=True)} {json.dumps(body, sort_keys=True)}"
    if key in cache:
        return cache[key]
    out = None
    for attempt in range(5):
        time.sleep(gap)
        try:
            if method == "GET":
                r = requests.get(url, params=params, headers={**UA, **(headers or {})}, timeout=60)
            else:
                r = requests.post(url, json=body, headers={**UA, **(headers or {})}, timeout=60)
        except requests.RequestException:
            time.sleep(5 * (attempt + 1)); continue
        status.setdefault(tag, {}).setdefault(r.status_code, 0)
        status[tag][r.status_code] += 1
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(min(60, 10 * (attempt + 1))); continue
        try:
            out = {"status": r.status_code, "body": r.json() if r.status_code == 200 else None}
        except ValueError:
            out = {"status": r.status_code, "body": None}
        break
    if out is not None:
        cache[key] = out
    return out


def eod_span(ticker: str):
    """First and last trading dates of a US line; prices dropped immediately."""
    k = f"SPAN {ticker}"
    if k in cache:
        return tuple(cache[k])
    r = None
    for attempt in range(4):
        try:
            r = requests.get(f"https://eodhd.com/api/eod/{ticker}.US",
                             params={"api_token": EOD_KEY, "fmt": "json", "period": "d"}, headers=UA, timeout=60)
        except requests.RequestException:
            time.sleep(5); continue
        if r.status_code in (429,) or r.status_code >= 500:
            time.sleep(10 * (attempt + 1)); continue
        break
    span = (None, None)
    if r is not None and r.status_code == 200:
        try:
            dates = [x["date"] for x in r.json() if isinstance(x, dict) and x.get("date")]
            if dates:
                span = (min(dates), max(dates))
        except ValueError:
            pass
    cache[k] = list(span)
    return span


def covers(span, day):
    return bool(span[0] and span[1] and span[0] <= day <= span[1])


# ------------------------------------------------------------------ listed universe (names -> US tickers)

def listed_index():
    idx = {}
    e = pd.read_csv("data/appeals/edgar_company_tickers.csv", dtype=str)
    for r in e.itertuples():
        idx.setdefault(normalise(r.title), r.ticker)
    for f in ("eodhd_US_active.csv", "eodhd_US_delisted.csv"):
        d = pd.read_csv(OUT / f, dtype=str)
        cols = {c.lower(): c for c in d.columns}
        d = d[d[cols.get("type", "Type")].fillna("").str.contains("Common Stock|ADR|Depositary", case=False)] \
            if cols.get("type") else d
        for r in d.itertuples():
            n, t = getattr(r, cols["name"]), getattr(r, cols["code"])
            if isinstance(n, str) and isinstance(t, str):
                idx.setdefault(normalise(n), t)
    return idx


# ------------------------------------------------------------------ Part 1: Wikidata acquirers

WD = "https://www.wikidata.org/w/api.php"


def wd_search(name):
    j = get(WD, {"action": "wbsearchentities", "search": name, "language": "en", "type": "item",
                 "limit": 7, "format": "json"}, gap=0.3, tag="wikidata")
    return [h["id"] for h in ((j or {}).get("body") or {}).get("search", [])]


def wd_entities(ids):
    if not ids:
        return {}
    j = get(WD, {"action": "wbgetentities", "ids": "|".join(ids), "props": "labels|aliases|claims",
                 "languages": "en", "format": "json"}, gap=0.3, tag="wikidata")
    return ((j or {}).get("body") or {}).get("entities", {})


def labels(ent):
    out = [((ent.get("labels") or {}).get("en") or {}).get("value", "")]
    out += [a.get("value", "") for a in (ent.get("aliases") or {}).get("en", [])]
    return [x for x in out if x]


def claim_items(ent, prop):
    vals = []
    for c in (ent.get("claims") or {}).get(prop, []):
        dv = (c.get("mainsnak") or {}).get("datavalue") or {}
        if isinstance(dv.get("value"), dict) and dv["value"].get("id"):
            vals.append(dv["value"]["id"])
    return vals


def wd_tickers(ent):
    out = []
    for c in (ent.get("claims") or {}).get("P414", []):
        for q in (c.get("qualifiers") or {}).get("P249", []):
            v = (q.get("datavalue") or {}).get("value")
            if isinstance(v, str):
                out.append(v.upper())
    return out


def acquirer_for(name, idx):
    """(acquirer label, US ticker) or (None, None)."""
    base = normalise(name)
    ids = wd_search(re.sub(r"(?i),?\s*(inc|corp|corporation|llc|ltd|co)\.?\b.*$", "", name).strip() or name)
    ents = wd_entities(ids)
    target = next((e for e in ents.values() if any(normalise(l) == base for l in labels(e))), None)
    if not target:
        return None, None, "no item"
    owners = claim_items(target, "P127") + claim_items(target, "P1366") + claim_items(target, "P749")
    if not owners:
        return None, None, "no owner"
    oents = wd_entities(owners[:10])
    for oid in owners:
        o = oents.get(oid) or {}
        for l in labels(o):
            t = idx.get(normalise(l))
            if t:
                return l, t, "ok"
        for t in wd_tickers(o):
            return (labels(o) or [oid])[0], t, "ok (wikidata ticker)"
    return None, None, "owner not US-listed"


# ------------------------------------------------------------------ Part 2: OpenFIGI overseas listings

def figi_us(name):
    if not FIGI_KEY:
        return None
    j = get("https://api.openfigi.com/v3/search", method="POST", headers={"X-OPENFIGI-APIKEY": FIGI_KEY},
            body={"query": name, "exchCode": "US"}, gap=3.1, tag="openfigi")
    base = normalise(name)
    for d in ((j or {}).get("body") or {}).get("data", []) or []:
        st = (d.get("securityType") or "") + " " + (d.get("securityType2") or "")
        if not re.search(r"Common Stock|ADR|Depositary", st, re.I):
            continue
        fn = re.sub(r"\s*-\s*(SPON|UNSP|SPONS|UNSPON)?\s*ADR.*$|\s*-\s*CL [A-Z]$|\s*-\s*ADR$", "", d.get("name") or "")
        if normalise(fn) == base and d.get("ticker"):
            return d["ticker"]
    return None


def main():
    if not EOD_KEY:
        sys.exit("EODHD_API_KEY missing")
    idx = listed_index()
    rows = []

    # Part 1
    m = pd.read_csv(OUT / "survivorship_matches.csv", dtype=str)
    ld = pd.read_csv(OUT / "listing_dates.csv", dtype=str)
    j = m.merge(ld, left_on="delisted_match", right_on="ticker", how="left")
    late = j[j.status.eq("ok") & (j.date > j.last_date)]
    done = {}
    for r in late.itertuples():
        if time.time() - T0 > MAX_SECONDS:
            break
        if r.name not in done:
            done[r.name] = acquirer_for(r.name, idx)
        acq, t, why = done[r.name]
        valid = bool(t) and covers(eod_span(t), r.date)
        rows.append(dict(part="acquirer", ruling=r.ruling, court=r.court, date=r.date, side=r.side, name=r.name,
                         via=r.delisted_match, parent=acq, ticker=t, note=why, valid=valid))
        save()

    # Part 2
    rs = pd.read_csv(OUT / "resolved_sides.csv", dtype=str)
    pool = rs[rs.tier.isin(["parent not US-listed", "LEI, no parent, not US-listed"])]
    hits = {}
    for r in pool.itertuples():
        if time.time() - T0 > MAX_SECONDS:
            break
        q = r.parent if isinstance(r.parent, str) and r.parent.strip() else r.name
        q = re.split(r"(?i),?\s+et al\.?", q)[0]
        if q not in hits:
            hits[q] = figi_us(q)
        t = hits[q]
        valid = bool(t) and covers(eod_span(t), r.date)
        rows.append(dict(part="overseas", ruling=r.ruling, court=r.court, date=r.date, side=r.side, name=r.name,
                         via=r.tier, parent=q, ticker=t, note="figi hit" if t else "no US line", valid=valid))
        save()

    d = pd.DataFrame(rows)
    d.to_csv(OUT / "parents_extra.csv", index=False)
    lines = ["# Further parent tiers: acquirers (Wikidata) and overseas US lines (OpenFIGI). Counts only.", "",
             f"Run {pd.Timestamp.utcnow():%Y-%m-%d %H:%M} UTC; elapsed {(time.time()-T0)/60:.0f} min; "
             f"HTTP status by source: {status}.", "",
             "| Part | Sides examined | Candidate parent found | Valid on ruling date | Rulings (valid) | Tickers (valid) |",
             "| --- | --- | --- | --- | --- | --- |"]
    for p, g in d.groupby("part") if len(d) else []:
        v = g[g.valid]
        lines.append(f"| {p} | {len(g)} | {g.ticker.notna().sum()} | {len(v)} | {v.ruling.nunique()} | "
                     f"{v.ticker.nunique()} |")
    if len(d):
        v = d[d.valid]
        lines += ["", f"Valid by court: {v.court.value_counts().to_dict()}; on or after 2023-01-01: "
                      f"{int((v.date >= '2023-01-01').sum())}.",
                  "Most frequent valid parents: " + "; ".join(f"{k} ({n})" for k, n in
                                                          v.ticker.value_counts().head(15).items()),
                  "", "Acquirer notes: " + str(d[d.part == 'acquirer'].note.value_counts().to_dict())]
    (OUT / "parents_extra_summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
