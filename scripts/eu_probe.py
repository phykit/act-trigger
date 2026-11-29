"""EU courts counts-only probe: General Court and Court of Justice judgments whose parties resolve to a company with a
US-listed line trading on the judgment date. No prices are fetched or read (EODHD history is read for first and last
trading dates only, prices discarded in memory).

Source: the Publications Office CELLAR SPARQL endpoint (free, no key). One query per court and case year for
judgments (CELEX document types CJ and TJ), English expression titles, which carry the parties as
"Judgment of ... .#<applicant> v <defendant>.#<subject>.#Case T-xx/yy.".
Resolution, as in the ITC probe: N (normalised name equals a listed line) then G (GLEIF parent equals a listed line),
each line trading on the judgment date. Moon-T rule 7 admits US lines only; other exchanges are reported, not counted.

Outputs (data/eu/): judgments.csv, parties_resolved.csv, eu_probe_summary.md.
"""
from __future__ import annotations

import json, re, sys, time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import itc_probe as ip  # noqa: E402  (listed_index, live_line, span cache)
from resolver import Gleif, gleif_entity, gleif_parent, normalise_v2, kind_of  # noqa: E402

OUT = Path("data/eu"); OUT.mkdir(parents=True, exist_ok=True)
EP = "https://publications.europa.eu/webapi/rdf/sparql"
UA = {"User-Agent": "act-trigger research", "Accept": "application/sparql-results+json"}
YEARS = range(2003, 2027)
T0 = time.time()
GLEIF_SECONDS = float(__import__("os").environ.get("EU_GLEIF_SECONDS", 2.3 * 3600))  # after this, tier N only
INSTITUTIONS = r"(European (Union )?Intellectual Property Office|Office for Harmonisation|European Commission|Commission|Council|European Parliament|European Central Bank|Single Resolution Board|European Chemicals Agency|European Medicines Agency|Kingdom|Republic|Federal Republic|Ireland|Hungary|Romania|Luxembourg|Grand Duchy|EUIPO|OHIM)"


def sparql(q):
    for attempt in range(5):
        try:
            r = requests.get(EP, params={"query": q, "format": "application/sparql-results+json"}, headers=UA, timeout=180)
            if r.status_code == 200:
                return r.json()["results"]["bindings"]
        except (requests.RequestException, ValueError):
            pass
        time.sleep(15 * (attempt + 1))
    return None


def judgments():
    rows, status = [], {}
    for typ in ("CJ", "TJ"):
        for y in YEARS:
            q = f"""PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
SELECT DISTINCT ?celex ?date ?title WHERE {{
 ?w cdm:resource_legal_type "{typ}"^^<http://www.w3.org/2001/XMLSchema#string> ;
    cdm:resource_legal_year "{y}"^^<http://www.w3.org/2001/XMLSchema#gYear> ;
    cdm:resource_legal_id_celex ?celex ; cdm:work_date_document ?date .
 ?e cdm:expression_belongs_to_work ?w ;
    cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/ENG> ;
    cdm:expression_title ?title . }}"""
            b = sparql(q)
            status[f"{typ}{y}"] = len(b) if b is not None else "failed"
            for x in b or []:
                rows.append(dict(court="GC" if typ == "TJ" else "CJ", celex=x["celex"]["value"],
                                 date=x["date"]["value"][:10], title=x["title"]["value"]))
            time.sleep(1)
    d = pd.DataFrame(rows).drop_duplicates("celex")
    return d, status


def parties(title):
    seg = title.split("#")
    if len(seg) < 2:
        return []
    names = re.split(r"\s+v\.?\s+", seg[1].rstrip(". "))
    out = []
    for side in names:
        side = re.sub(r"\(.*?\)", "", side)
        for p in re.split(r"\s+and\s+(?=[A-Z])|;\s*", side):
            p = re.sub(r"\s*,?\s*(and others|and Others|et al\.?)$", "", p).strip(" ,.")
            if p and p.lower() not in ('others', 'other') and not re.fullmatch(INSTITUTIONS + r".*", p) and len(p) > 2:
                out.append(p)
    return out


def main():
    if (OUT / "judgments.csv").exists():          # resume: reuse the committed judgment list, so the GLEIF budget goes further
        d, status = pd.read_csv(OUT / "judgments.csv", dtype=str), {"reused": "judgments.csv"}
    else:
        d, status = judgments()
        d.to_csv(OUT / "judgments.csv", index=False)
    idx = ip.listed_index()
    g = Gleif(OUT / "gleif_cache_eu.json")   # committed, so each run resumes where the last stopped
    rows, done = [], {}
    for j in d.itertuples():
        for nm in parties(j.title):
            if kind_of(nm) != "company" and not normalise_v2(nm) in idx:
                continue
            key = (nm, j.date)
            if key not in done:
                tier, code, ex, parent = None, None, None, None
                hit = ip.live_line(idx.get(normalise_v2(nm), []), j.date)
                if hit:
                    tier, (code, ex) = "N", hit
                elif not re.search(r"trade ?mark", j.title, re.I) and time.time() - T0 < GLEIF_SECONDS:
                    # GLEIF only for non-trademark cases and within the time budget (1.05 s a call)
                    ent = gleif_entity(g, nm)
                    if ent and ent.get("status") == "found":
                        par = gleif_parent(g, ent["lei"])
                        if par and par.get("name") and (not par.get("start") or par["start"] <= j.date):
                            hit = ip.live_line(idx.get(normalise_v2(par["name"]), []), j.date)
                            if hit:
                                tier, (code, ex), parent = "G", hit, par["name"]
                done[key] = (tier, code, ex, parent)
            tier, code, ex, parent = done[key]
            rows.append(dict(court=j.court, celex=j.celex, date=j.date, name=nm, tier=tier, code=code,
                             exchange=ex, parent=parent,
                             trademark=bool(re.search(r"trade ?mark", j.title, re.I)),
                             subject=(j.title.split("#")[2][:80] if len(j.title.split("#")) > 2 else "")))
    g.save()
    ip.SPAN_CACHE.write_text(json.dumps(ip.spans))
    r = pd.DataFrame(rows)
    r.to_csv(OUT / "parties_resolved.csv", index=False)
    m = r[r.tier.notna()] if len(r) else r
    us = m[m.exchange == "US"] if len(m) else m
    usd = us.drop_duplicates(["code", "date"]) if len(us) else us
    fails = [k for k, v in status.items() if v == "failed"]
    lines = ["# EU courts (General Court and Court of Justice): counts only, no prices", "",
             f"Run {pd.Timestamp.utcnow():%Y-%m-%d %H:%M} UTC. Judgments retrieved: {len(d)} "
             f"(GC {int((d.court == 'GC').sum())}, CJ {int((d.court == 'CJ').sum())}); failed year-queries: {fails or 'none'}. "
             f"GLEIF calls {g.calls}, statuses {dict(g.status)}.", "",
             "| Measure | Party-events | Judgments | Lines |", "| --- | --- | --- | --- |",
             f"| Company parties examined | {len(r)} | {r.celex.nunique() if len(r) else 0} | |",
             f"| Matched to any listed line | {len(m)} | {m.celex.nunique() if len(m) else 0} | {m.code.nunique() if len(m) else 0} |",
             f"| Matched to a US line (Moon-T rule 7) | {len(us)} | {us.celex.nunique() if len(us) else 0} | {us.code.nunique() if len(us) else 0} |",
             f"| US line, one per (ticker, date) | {len(usd)} | | |"]
    if len(us):
        lines += ["", f"US-line events by court: {us.court.value_counts().to_dict()}; trademark cases among them: "
                      f"{int(us.trademark.sum())}; on or after 2023-01-01: {int((us.date >= '2023-01-01').sum())}.",
                  "By tier: " + str(us.tier.value_counts().to_dict()),
                  "Other exchanges (not counted): " + str(m[m.exchange != 'US'].exchange.value_counts().to_dict()),
                  f"GLEIF stage stopped by time budget: {time.time() - T0 >= GLEIF_SECONDS}. " + "Most frequent: " + "; ".join(f"{k} ({n})" for k, n in us.code.value_counts().head(20).items())]
    lines += ["", "Reading: candidate events, not reacting events. They would join the pooled Moon-T only under the "
                  "frozen specification; none has been seen by Earth, Moon or Tide."]
    (OUT / "eu_probe_summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
