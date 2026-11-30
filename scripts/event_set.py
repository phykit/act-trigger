"""Moon-T eligible event set under the draft rules, counts only (no prices kept).

Pools: new appellate links (GLEIF in force, date-valid delisted, acquirers, overseas US lines, Tier C accepted),
ITC Section 337 parties, EU court parties. For each party-event:
  rule 7  - line choice: the issuer's home-market primary listing if it traded on day 0, else the US line;
  rule 8  - one event per (issuer, day 0);
  rule 8b - day 0: first session of the line's market after publication (Asian lines on US-dated decisions: next day);
  rule 16a- at least 260 sessions of history before day 0 (approximated as 380 calendar days from first trading date).
EODHD history is read for first and last trading dates only; prices are discarded in memory.

Outputs: data/eventset/events.csv and data/eventset/summary.md.
"""
from __future__ import annotations

import datetime as dt
import json, sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import itc_probe as ip  # noqa: E402  (listed_index, span, spans cache)
from resolver import normalise_v2  # noqa: E402

OUT = Path("data/eventset"); OUT.mkdir(parents=True, exist_ok=True)
ASIA = {"KO", "KQ", "TSE", "HK", "TW", "SHG", "SHE"}
HOLDOUT = "2023-01-01"
# Home market = the exchange of the issuer's ISIN country (rule 7). Secondary lines (e.g. LSE international order
# book lines for US companies) are therefore never chosen over the home line.
HOME = {"US": {"US"}, "GB": {"LSE"}, "JE": {"LSE"}, "GG": {"LSE"}, "IE": {"LSE", "US"}, "DE": {"XETRA"},
        "FR": {"PA"}, "NL": {"AS"}, "CH": {"SW"}, "KR": {"KO", "KQ"}, "JP": {"TSE"}, "HK": {"HK"}, "KY": {"HK", "US"},
        "BM": {"HK", "US"}, "TW": {"TW"}, "CN": {"SHG", "SHE", "HK"}}


def isin_index():
    """normalised name -> list of (code, exchange, isin country) from the EODHD lists cached by the ITC probe."""
    out = {}
    for f in Path("data/itc").glob("eodhd_*.csv"):
        try:
            t = pd.read_csv(f, dtype=str)
        except Exception:
            continue
        if "Type" in t:
            t = t[t["Type"].fillna("").str.contains("Common Stock|ADR|Depositary|Preferred", case=False)]
        ex = f.stem.replace("eodhd_", "").replace("_delisted", "")
        for r in t.itertuples():
            n, c, i = getattr(r, "Name", None), getattr(r, "Code", None), getattr(r, "Isin", None)
            if isinstance(n, str) and isinstance(c, str):
                out.setdefault(normalise_v2(n), []).append((c, ex, i[:2] if isinstance(i, str) and len(i) > 2 else None))
    return out


def rows():
    r = []
    rs = pd.read_csv("data/resolver/resolved_sides.csv", dtype=str)
    g = rs[rs.tier.isin(["G", "G-self"]) & rs.in_force_on_ruling_date.astype(str).str.lower().isin(["true", "1"])]
    r += [("appellate", x.parent if isinstance(x.parent, str) else x.name, x.ticker, "US", x.date[:10], "US") for x in g.itertuples()]
    sm = pd.read_csv("data/resolver/survivorship_matches.csv", dtype=str)
    ld = pd.read_csv("data/resolver/listing_dates.csv", dtype=str)
    j = sm.merge(ld, left_on="delisted_match", right_on="ticker")
    j = j[j.status.eq("ok") & (j.date >= j.first_date) & (j.date <= j.last_date)]
    r += [("appellate", x.name, x.delisted_match, "US", x.date[:10], "US") for x in j.itertuples()]
    pe = pd.read_csv("data/resolver/parents_extra.csv", dtype=str)
    pe = pe[pe.valid.str.lower() == "true"]
    r += [("appellate", x.parent if isinstance(x.parent, str) else x.name, x.ticker, "US", x.date[:10], "US") for x in pe.itertuples()]
    tc = pd.read_csv("data/resolver/tier_c_links.csv", dtype=str)
    tc = tc[tc.accepted.notna()]
    r += [("appellate", x.parent if isinstance(x.parent, str) else x.name, x.accepted, "US", x.date[:10], "US") for x in tc.itertuples()]
    it = pd.read_csv("data/itc/parties_resolved.csv", dtype=str)
    it = it[it.tier.notna()]
    r += [("itc", x.parent if isinstance(x.parent, str) else x.name, x.code, x.exchange, x.date[:10], "US") for x in it.itertuples()]
    eu = pd.read_csv("data/eu/parties_resolved.csv", dtype=str)
    eu = eu[eu.tier.notna()]
    r += [("eu", x.parent if isinstance(x.parent, str) else x.name, x.code, x.exchange, x.date[:10], "EU") for x in eu.itertuples()]
    return pd.DataFrame(r, columns=["pool", "issuer", "code", "exchange", "date", "published_in"])


def day0(date, exchange, published_in):
    d = dt.date.fromisoformat(date)
    if exchange in ASIA and published_in == "US":
        d += dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d.isoformat()


def main():
    d = rows()
    ip.listed_index()          # ensures the EODHD lists are cached locally
    idx = isin_index()
    out, stats = [], {"no line on day 0": 0, "short history (16a)": 0}
    for x in d.itertuples():
        cands = idx.get(normalise_v2(x.issuer), []) if isinstance(x.issuer, str) else []
        ctry = next((c[2] for c in cands if c[2]), None)
        home = [(c[0], c[1]) for c in cands if ctry and c[1] in HOME.get(ctry, set())]
        us = [(c[0], c[1]) for c in cands if c[1] == "US"]
        lines = home + us + [(x.code, x.exchange)]
        chosen = None
        for code, ex in lines:                       # rule 7: home market first, then US
            if not isinstance(code, str):
                continue
            z = day0(x.date, ex, x.published_in)
            a, b = ip.span(code, ex)
            if a and b and a <= z <= b:
                chosen = (code, ex, z, a)
                break
        if not chosen:
            stats["no line on day 0"] += 1
            continue
        code, ex, z, first = chosen
        if (dt.date.fromisoformat(z) - dt.date.fromisoformat(first)).days < 380:
            stats["short history (16a)"] += 1
            continue
        out.append(dict(isin_country=ctry, pool=x.pool, issuer=normalise_v2(x.issuer) if isinstance(x.issuer, str) else code,
                        line=f"{code}.{ex}", exchange=ex, day0=z))
    ip.SPAN_CACHE.write_text(json.dumps(ip.spans))
    e = pd.DataFrame(out)
    e = e.drop_duplicates(["line", "day0"]).drop_duplicates(["issuer", "day0"])   # rule 8
    e.to_csv(OUT / "events.csv", index=False)
    prim, hold = e[e.day0 < HOLDOUT], e[e.day0 >= HOLDOUT]
    lines = ["# Moon-T eligible event set under the draft rules (counts only, no prices)", "",
             f"Run {pd.Timestamp.utcnow():%Y-%m-%d %H:%M} UTC. Party-events in: {len(d)}; dropped: {stats}.", "",
             "| Pool | Primary (before 2023) | Holdout (2023 on) | Total |", "| --- | --- | --- | --- |"]
    for p in ("appellate", "itc", "eu"):
        lines.append(f"| {p} | {int((prim.pool == p).sum())} | {int((hold.pool == p).sum())} | {int((e.pool == p).sum())} |")
    lines += [f"| **All** | **{len(prim)}** | **{len(hold)}** | **{len(e)}** |", "",
              "By exchange (primary): " + str(prim.exchange.value_counts().to_dict()),
              "By ISIN country (primary): " + str(prim.isin_country.value_counts().head(12).to_dict()), "",
              f"Required for n* at delta 0.25 and a 6 per cent reaction rate: about 2,500 primary events; "
              f"shortfall {max(0, 2500 - len(prim))}."]
    (OUT / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
# rerun 2026-11-30T04:26Z after EU GLEIF completion
