"""Re-resolves the ITC and EU GLEIF parent links (tier G in data/itc/ and data/eu/parties_resolved.csv) to record each relationship's start
date, which the ITC probe used but did not write. The point-in-time rule is the appellate resolver's: the link counts
only if the relationship's earliest start date is on or before the decision date (scripts/resolver.py). Names and
dates only; no price is read. Reads GLEIF through the shared cache (data/resolver/gleif_cache.json), calling the API
only for entries not already cached.

Output: data/itc/ and data/eu/gleif_link_dates.csv, one row per tier G party-event, with parent, LEI, level, start and in_force.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from appeals_common import ROOT, log  # noqa: E402
from resolver import Gleif, gleif_entity, gleif_parent  # noqa: E402

ITC = ROOT / "data" / "itc"
RES = ROOT / "data" / "resolver"


def resolve(g: Gleif, p: pd.DataFrame, cache: dict) -> pd.DataFrame:
    out = []
    for r in p[p["tier"] == "G"].itertuples(index=False):
        if r.name not in cache:
            ent = gleif_entity(g, r.name)
            par = gleif_parent(g, ent["lei"]) if ent and ent.get("status") == "found" else None
            cache[r.name] = (ent, par)
        ent, par = cache[r.name]
        start = (par or {}).get("start")
        row = r._asdict()
        row.update(party_lei=(ent or {}).get("lei", ""), parent_lei=(par or {}).get("lei", ""),
                   parent_name_gleif=(par or {}).get("name", ""), level=(par or {}).get("level", ""),
                   relationship_start=start or "", in_force=("" if not start else str(start <= r.date[:10])))
        out.append(row)
    return pd.DataFrame(out)


def main() -> None:
    g = Gleif(RES / "gleif_cache.json")
    cache: dict[str, tuple] = {}
    for label, folder in (("ITC", ITC), ("EU", ROOT / "data" / "eu")):
        f = folder / "parties_resolved.csv"
        if not f.exists():
            continue
        d = resolve(g, pd.read_csv(f, dtype=str, keep_default_na=False), cache)
        d.to_csv(folder / "gleif_link_dates.csv", index=False)
        log(f"{label} GLEIF links: {len(d)}; start date found {int((d['relationship_start'] != '').sum())}; "
            f"in force on the decision date {int((d['in_force'] == 'True').sum())}; started after it "
            f"{int((d['in_force'] == 'False').sum())}")
    g.save()
    log(f"GLEIF calls this run {g.calls}")


if __name__ == "__main__":
    main()
