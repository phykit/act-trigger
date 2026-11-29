"""PTAB counts-only probe (prepared 29 November 2026; runs once the USPTO_API_KEY secret exists). No prices kept.

Source: USPTO Open Data Portal PTAB API v3, https://data.uspto.gov/api/v1 (header X-API-KEY). AIA trial final written
decisions (IPR, PGR, CBM), 2012 to date. The field layout of ODP PTAB v3 is read from the first response and logged
(data/ptab/schema_sample.json), and party names are taken from any field whose path names a petitioner, patent owner
or real party in interest, so a renamed field does not silently drop parties.

Events: the final written decision date. Parties: petitioners, patent owners and real parties in interest.
Resolution as the ITC probe: N (name equals a listed line), then G (GLEIF parent), each trading on the decision date.
Directly listed PTAB parties are eligible: Tide v1's PTAB arms never ran (results/tide_result_2026-10-31.md).

Outputs (data/ptab/): decisions.csv, parties_resolved.csv, ptab_probe_summary.md, schema_sample.json.
"""
from __future__ import annotations

import json, os, re, sys, time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import itc_probe as ip  # noqa: E402
from resolver import Gleif, gleif_entity, gleif_parent, normalise_v2, kind_of  # noqa: E402

OUT = Path("data/ptab"); OUT.mkdir(parents=True, exist_ok=True)
KEY = os.environ.get("USPTO_API_KEY", "")
BASE = "https://data.uspto.gov/api/v1/patent/trials"
T0 = time.time()
BUDGET = float(os.environ.get("PTAB_SECONDS", 2.3 * 3600))
PARTY = re.compile(r"(petitioner|patentowner|patent_owner|respondent|realparty|real_party|partyname)", re.I)
DATEF = re.compile(r"(decision.*date|date.*decision|issue.*date)", re.I)


def get(path, params):
    for attempt in range(6):
        try:
            r = requests.get(f"{BASE}/{path}", params=params, headers={"X-API-KEY": KEY, "Accept": "application/json"},
                             timeout=120)
        except requests.RequestException:
            time.sleep(10); continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(min(120, 15 * (attempt + 1))); continue
        if r.status_code != 200:
            print(f"PTAB {path} {r.status_code}: {r.text[:300]}")
            return None
        return r.json()
    return None


def walk(o, path=""):
    """Yield (path, value) for every scalar in a nested JSON object."""
    if isinstance(o, dict):
        for k, v in o.items():
            yield from walk(v, f"{path}.{k}" if path else k)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v, path)
    else:
        yield path, o


def decisions():
    rows, offset, first = [], 0, True
    while time.time() - T0 < BUDGET / 2:
        j = get("decisions/search", {"q": "decisionTypeCategory:\"Final Written Decision\"", "offset": offset,
                                       "limit": 100})
        if not j:
            break
        recs = next((v for v in j.values() if isinstance(v, list)), [])
        if first:
            (OUT / "schema_sample.json").write_text(json.dumps({"top": list(j.keys()), "record": recs[:1]}, indent=1)[:20000])
            first = False
        if not recs:
            break
        for rec in recs:
            flat = list(walk(rec))
            date = next((str(v)[:10] for p, v in flat if DATEF.search(p) and isinstance(v, str) and re.match(r"\d{4}-\d{2}-\d{2}", v)), None)
            trial = next((str(v) for p, v in flat if re.search(r"trialnumber|proceedingnumber", p, re.I)), None)
            names = sorted({str(v).strip() for p, v in flat if PARTY.search(p) and isinstance(v, str) and len(v) > 2})
            rows.append(dict(trial=trial, date=date, parties="|".join(names)))
        offset += len(recs)
        time.sleep(0.5)
    return pd.DataFrame(rows).dropna(subset=["date"]).drop_duplicates(["trial", "date"])


def main():
    if not KEY:
        print("USPTO_API_KEY not set: nothing to do.")
        return
    d = decisions()
    d.to_csv(OUT / "decisions.csv", index=False)
    idx = ip.listed_index()
    g = Gleif(OUT / "gleif_cache_ptab.json")
    rows, done = [], {}
    for x in d.itertuples():
        for nm in [n for n in str(x.parties).split("|") if n]:
            key = (nm, x.date)
            if key not in done:
                tier, code, ex, parent = None, None, None, None
                hit = ip.live_line(idx.get(normalise_v2(nm), []), x.date)
                if hit:
                    tier, (code, ex) = "N", hit
                elif kind_of(nm) == "company" and time.time() - T0 < BUDGET:
                    ent = gleif_entity(g, nm)
                    if ent and ent.get("status") == "found":
                        par = gleif_parent(g, ent["lei"])
                        if par and par.get("name") and (not par.get("start") or par["start"] <= x.date):
                            hit = ip.live_line(idx.get(normalise_v2(par["name"]), []), x.date)
                            if hit:
                                tier, (code, ex), parent = "G", hit, par["name"]
                done[key] = (tier, code, ex, parent)
            tier, code, ex, parent = done[key]
            rows.append(dict(trial=x.trial, date=x.date, name=nm, tier=tier, code=code, exchange=ex, parent=parent))
    g.save()
    ip.SPAN_CACHE.write_text(json.dumps(ip.spans))
    r = pd.DataFrame(rows, columns=["trial", "date", "name", "tier", "code", "exchange", "parent"])
    r.to_csv(OUT / "parties_resolved.csv", index=False)
    m = r[r.tier.notna()]
    u = m.drop_duplicates(["code", "date"])
    lines = ["# PTAB final written decisions: counts only, no prices", "",
             f"Run {pd.Timestamp.utcnow():%Y-%m-%d %H:%M} UTC. Decisions: {len(d)}; party-events: {len(r)}; "
             f"matched: {len(m)} (one per line and date {len(u)}; before 2023 {int((u.date < '2023-01-01').sum())}); "
             f"by tier {m.tier.value_counts().to_dict()}; by exchange {m.exchange.value_counts().to_dict()}.",
             "Most frequent: " + "; ".join(f"{k} ({n})" for k, n in m.code.value_counts().head(20).items())]
    (OUT / "ptab_probe_summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
