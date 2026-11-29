"""Irish courts counts-only probe (29 Nov 2026). No prices kept; judgment text not downloaded.

Source: judgments.courts.ie public listing (title, court, date delivered). Re-use permitted free of charge with the
Courts Service named as source (courts.ie, Re-use of information). robots.txt of the host is read at start and obeyed,
with its Crawl-delay (10 s on www.courts.ie) and never less than 10 s between requests.

Resumable in two phases, state in data/ie/:
  1. LIST: page through the listing (newest first), appending to judgments.csv; list_state.json keeps the next page.
  2. RESOLVE (once the listing is complete): parties from "A -v- B & Ors" titles, then tier N (name equals a listed
     line) and tier G (GLEIF parent), as the EU probe; output parties_resolved.csv and ie_probe_summary.md.
"""
from __future__ import annotations

import json, os, re, sys, time
from pathlib import Path
from urllib import robotparser
from urllib.parse import urljoin

import pandas as pd
import requests
from lxml import html

sys.path.insert(0, str(Path(__file__).resolve().parent))
import itc_probe as ip  # noqa: E402
from resolver import Gleif, gleif_entity, gleif_parent, normalise_v2, kind_of  # noqa: E402

OUT = Path("data/ie"); OUT.mkdir(parents=True, exist_ok=True)
HOST = "https://judgments.courts.ie"
UA = {"User-Agent": "act-trigger research"}
T0 = time.time()
BUDGET = float(os.environ.get("IE_SECONDS", 2.4 * 3600))
STATE, LIST = OUT / "list_state.json", OUT / "judgments.csv"
STATE_BODIES = r"(Minister|Director of Public Prosecutions|DPP|Attorney General|Ireland|An Bord Pleanála|Revenue|Commissioners|Tribunal|Council|Data Protection Commission|Garda|Health Service Executive|Legal Aid Board|Child and Family Agency|The People|Courts Service|State)"


def robots():
    rp = robotparser.RobotFileParser()
    try:
        r = requests.get(HOST + "/robots.txt", headers=UA, timeout=30)
        rp.parse(r.text.splitlines() if r.status_code == 200 else [])
    except requests.RequestException:
        rp.parse([])
    delay = max(10.0, float(rp.crawl_delay("*") or 0))
    return rp, delay


def items(doc):
    """(id, title, date, court) for each judgment on a listing page, from the smallest container holding one link."""
    out = {}
    for a in doc.xpath("//a[@href]"):
        m = re.search(r"/judgments/(\d+)(?:\?|$)", a.get("href"))
        if not m or m.group(1) in out:
            continue
        box = a
        while box.getparent() is not None:
            par = box.getparent()
            ids = {re.search(r"/judgments/(\d+)", h).group(1) for h in par.xpath(".//a/@href") if re.search(r"/judgments/\d+", h)}
            if len(ids) > 1:
                break
            box = par
        txt = [t.strip() for t in box.xpath(".//text()") if t.strip()]
        dates = [t for t in txt if re.fullmatch(r"\d{2}/\d{2}/\d{4}", t)] or re.findall(r"\d{2}/\d{2}/\d{4}", " ".join(txt))
        court = next((t for t in txt if re.search(r"(Supreme Court|Court of Appeal|High Court|Circuit Court|District Court|Court of Criminal Appeal)$", t)), "")
        title = (a.text_content() or "").strip()
        if len(title) < 5 or "-v-" not in title and " v " not in title:
            title = next((t for t in txt if "-v-" in t or " v " in t), title)
        d = pd.to_datetime(dates[0], dayfirst=True, errors="coerce") if dates else pd.NaT
        out[m.group(1)] = dict(id=m.group(1), title=title, date=None if pd.isna(d) else d.strftime("%Y-%m-%d"), court=court)
    return list(out.values())


def list_phase(rp, delay):
    st = json.loads(STATE.read_text()) if STATE.exists() else {"next_page": 1, "complete": False, "empty_run": 0}
    have = pd.read_csv(LIST, dtype=str) if LIST.exists() else pd.DataFrame(columns=["id", "title", "date", "court"])
    seen = set(have.id)
    new_rows = []
    while not st["complete"] and time.time() - T0 < BUDGET:
        url = f"{HOST}/judgments?page={st['next_page']}"
        if not rp.can_fetch(UA["User-Agent"], url):
            print("robots.txt disallows", url); st["complete"] = True; st["robots_block"] = True; break
        try:
            r = requests.get(url, headers=UA, timeout=60)
        except requests.RequestException as e:
            print("error", e); time.sleep(60); continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(120); continue
        got = items(html.fromstring(r.content)) if r.status_code == 200 else []
        fresh = [x for x in got if x["id"] not in seen]
        seen.update(x["id"] for x in fresh)
        new_rows += fresh
        st["empty_run"] = 0 if got else st["empty_run"] + 1
        if st["next_page"] == 1:
            (OUT / "page1_sample.json").write_text(json.dumps(got[:5], indent=1))
        if st["empty_run"] >= 3:
            st["complete"] = True
        st["next_page"] += 1
        if st["next_page"] % 25 == 0:
            pd.concat([have, pd.DataFrame(new_rows)]).to_csv(LIST, index=False); STATE.write_text(json.dumps(st))
            print(f"page {st['next_page']}, judgments {len(seen)}")
        time.sleep(delay)
    have = pd.concat([have, pd.DataFrame(new_rows)]).drop_duplicates("id")
    have.to_csv(LIST, index=False); STATE.write_text(json.dumps(st))
    return st, have


def parties(title):
    t = re.sub(r"\[No\.?\s*\d+\]|\(.*?\)", "", str(title))
    out = []
    for side in re.split(r"\s+-?v-?\s+|\s+-v-\s+", t):
        for p in re.split(r"\s*&\s*|\s+and\s+(?=[A-Z])|,\s*", side):
            p = re.sub(r"\b(Ors|Others|Anor|Another)\b\.?", "", p).strip(" ,.-")
            if len(p) > 2 and not re.search(STATE_BODIES, p) and not re.fullmatch(r"[A-Z]{1,3}", p):
                out.append(p)
    return out


def resolve(d):
    idx = ip.listed_index()
    g = Gleif(OUT / "gleif_cache_ie.json")
    rows, done = [], {}
    for j in d.dropna(subset=["date"]).itertuples():
        for nm in parties(j.title):
            if kind_of(nm) != "company" and normalise_v2(nm) not in idx:
                continue
            key = (nm, j.date)
            if key not in done:
                tier, code, ex, parent = None, None, None, None
                hit = ip.live_line(idx.get(normalise_v2(nm), []), j.date)
                if hit:
                    tier, (code, ex) = "N", hit
                elif time.time() - T0 < BUDGET:
                    ent = gleif_entity(g, nm)
                    if ent and ent.get("status") == "found":
                        par = gleif_parent(g, ent["lei"])
                        if par and par.get("name") and (not par.get("start") or par["start"] <= j.date):
                            hit = ip.live_line(idx.get(normalise_v2(par["name"]), []), j.date)
                            if hit:
                                tier, (code, ex), parent = "G", hit, par["name"]
                done[key] = (tier, code, ex, parent)
            tier, code, ex, parent = done[key]
            rows.append(dict(id=j.id, court=j.court, date=j.date, name=nm, tier=tier, code=code, exchange=ex, parent=parent))
    g.save()
    ip.SPAN_CACHE.write_text(json.dumps(ip.spans))
    return pd.DataFrame(rows, columns=["id", "court", "date", "name", "tier", "code", "exchange", "parent"])


def main():
    rp, delay = robots()
    st, d = list_phase(rp, delay)
    lines = ["# Irish courts (judgments.courts.ie): counts only, no prices", "",
             f"Run {pd.Timestamp.utcnow():%Y-%m-%d %H:%M} UTC. Crawl delay {delay:.0f} s. Listing complete: {st['complete']}; "
             f"next page {st['next_page']}; judgments listed {len(d)}; dated {int(d.date.notna().sum())}; "
             f"earliest {d.date.min()}; latest {d.date.max()}; by court {d.court.value_counts().head(8).to_dict()}."]
    if st["complete"] and time.time() - T0 < BUDGET:
        r = resolve(d)
        r.to_csv(OUT / "parties_resolved.csv", index=False)
        m = r[r.tier.notna()]
        u = m.drop_duplicates(["code", "date"])
        lines += ["", f"Company parties examined {len(r)}; matched {len(m)}; one per (line, date) {len(u)}; "
                      f"before 2023 {int((u.date < '2023-01-01').sum())}; by tier {m.tier.value_counts().to_dict()}; "
                      f"by exchange {m.exchange.value_counts().to_dict()}.",
                  "Most frequent: " + "; ".join(f"{k} ({n})" for k, n in m.code.value_counts().head(20).items())]
    else:
        lines += ["", "Resolution not yet run: push data/ie/ie_trigger.txt to resume."]
    (OUT / "ie_probe_summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
