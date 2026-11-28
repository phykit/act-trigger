"""Tier A probe: Federal Circuit certificates of interest in CourtListener's RECAP archive (counts only, no prices).

Federal Circuit Rule 47.4(a)(3) requires each party's certificate of interest to name every parent corporation and
every publicly held company owning 10% or more of its stock. This probe asks, for the Federal Circuit rulings in the
Earth universe that have at least one company side: i) how many have a certificate of interest in RECAP; ii) how many
of those documents are available as text; iii) on a sample, whether the parent section can be parsed and its names
matched to a listed company. It fetches court documents only; no prices and no returns.

Run: COURTLISTENER_TOKEN=... python scripts/cert_probe.py
Writes data/resolver/cert_probe_rulings.csv, cert_probe_parsed.csv, cert_probe_summary.md and cl_cache.json.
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
from rulings_common import ROOT, log  # noqa: E402
from resolver import edgar_index, kind_of, normalise_v2  # noqa: E402

OUT = ROOT / "data" / "resolver"
ADATA = ROOT / "data" / "appeals"
API = "https://www.courtlistener.com/api/rest/v4"
GAP = 1.5                      # seconds between calls; one job at a time, honouring Retry-After
SAMPLE = int(os.environ.get("CERT_SAMPLE", 150))
MAX_SECONDS = float(os.environ.get("CERT_MAX_SECONDS", 2.5 * 3600))
T_START = time.time()


class Throttled(Exception):
    """CourtListener asked for a long wait (daily allowance spent) or the run deadline is near: stop cleanly."""


class CL:
    def __init__(self) -> None:
        self.hdr = {"User-Agent": "act-trigger research scripts (https://github.com/phykit/act-trigger)"}
        tok = os.environ.get("COURTLISTENER_TOKEN")
        if tok:
            self.hdr["Authorization"] = "Token " + tok
        self.path = OUT / "cl_cache.json"
        self.cache: dict = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.last = 0.0
        self.calls = 0
        self.status: Counter = Counter()

    def get(self, path: str, params: dict) -> dict:
        key = path + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        if key in self.cache:
            return self.cache[key]
        out: dict = dict(status=-1)
        for attempt in range(6):
            wait = GAP - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            try:
                r = requests.get(API + path, params=params, headers=self.hdr, timeout=90)
            except requests.RequestException as exc:
                out = dict(status=-1, error=str(exc)[:120])
                time.sleep(10 * (attempt + 1))
                continue
            self.calls += 1
            if r.status_code == 429 or r.status_code >= 500:
                wait = int(r.headers.get("Retry-After", 0) or 0) or 30 * (attempt + 1)
                if wait > 120 or time.time() + wait - T_START > MAX_SECONDS:
                    log(f"CourtListener {r.status_code}; Retry-After {wait}s: stopping cleanly, cache kept for the next run")
                    self.save()
                    raise Throttled(f"{r.status_code} retry-after {wait}")
                log(f"CourtListener {r.status_code}; waiting {wait}s")
                time.sleep(wait)
                out = dict(status=r.status_code)
                continue
            out = dict(status=r.status_code, body=r.json() if r.status_code == 200 else None)
            break
        self.status[out.get("status")] += 1
        if out.get("status") == 200:
            self.cache[key] = out
        if self.calls % 10 == 0:
            self.save()
        return out

    def save(self) -> None:
        OUT.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.cache))


def cl_docket(govinfo_docket: str) -> str | None:
    """'12-01034' (GovInfo) -> '12-1034' (court and CourtListener); the first docket of a consolidated list."""
    m = re.search(r"(\d{2})-0*(\d{1,5})", str(govinfo_docket))
    return f"{m.group(1)}-{int(m.group(2))}" if m else None


PARENT_HEAD = re.compile(r"(?is)(parent\s+corporations?.{0,400}?(?:10\s*%|ten\s+percent|10\s+percent).{0,200}?(?:stock|shares)[^\n]*)")
STOP = re.compile(r"(?im)^\s*(?:4\.|5\.|6\.|legal\s+representatives|related\s+cases|organizational\s+victims|i\s+certify|dated?:)")


def parent_names(text: str) -> list[str]:
    """Names in the parent-corporation section of a certificate of interest; empty if none or 'None'."""
    m = PARENT_HEAD.search(text or "")
    if not m:
        return []
    tail = text[m.end(): m.end() + 2500]
    stop = STOP.search(tail)
    seg = tail[: stop.start()] if stop else tail
    seg = re.sub(r"\s+", " ", seg)
    out: list[str] = []
    for m in ENTITY.finditer(seg):
        name = re.sub(r"(?i)^(?:and|the|is|by|of|owned|wholly|a|an)\s+", "", m.group(1).strip(" ,.*")).strip()
        while re.match(r"(?i)^(?:and|the|is|by|of|owned|wholly|a|an)\s+", name):
            name = re.sub(r"(?i)^(?:and|the|is|by|of|owned|wholly|a|an)\s+", "", name)
        if name and normalise_v2(name) and name not in out:
            out.append(name[:160])
    return out[:12]


ENTITY = re.compile(r"((?:[A-Z][\w&'\-]*\.?,?\s+){0,7}?(?:[A-Z][\w&'\-]*\.?,?\s+)?"
                    r"(?:Inc|Incorporated|Corp|Corporation|LLC|L\.L\.C|Ltd|Limited|plc|PLC|AG|N\.V|S\.A|SE|Co|Company|Holdings|LP|L\.P)\b\.?)")


def main() -> None:
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    u = pd.read_csv(ADATA / "universe.csv", dtype={"docket": str})
    p = pd.read_csv(ADATA / "party_map.csv", dtype=str)
    p["ruling"] = p["ruling"].astype(int)
    p["kind"] = p["name"].map(kind_of)
    has_co = set(p.loc[(p["kind"] == "company") | p["basis"].isin(["listed", "ex21 parent"]), "ruling"])
    cafc = u[(u["court"] == "cafc") & (u.index.isin(has_co))].copy()
    cafc["cl_docket"] = cafc["docket"].map(cl_docket)
    log(f"cert probe: {len(cafc)} Federal Circuit rulings with a company side")
    cl = CL()
    rows, docs_for_sample = [], []
    stopped = False
    for i, r in cafc.iterrows():
        if time.time() - t0 > MAX_SECONDS:
            stopped = True
            break
        if not r["cl_docket"]:
            rows.append(dict(ruling=i, docket=r["docket"], status="no docket"))
            continue
        try:
            res = cl.get("/search/", {"type": "r", "court": "cafc", "docket_number": r["cl_docket"], "q": '"certificate of interest"'})
        except Throttled:
            stopped = True
            break
        body = res.get("body") or {}
        n_docs, n_avail, mismatch = 0, 0, 0
        for it in body.get("results", []) or []:
            dn = str(it.get("docketNumber") or it.get("docket_number") or "")
            if dn and cl_docket(dn) != r["cl_docket"]:
                mismatch += 1
                continue
            for d in (it.get("recap_documents") or [it]):
                desc = str(d.get("description") or d.get("short_description") or "")
                if "interest" not in desc.lower() and "certificate" not in desc.lower() and "brief" not in desc.lower():
                    continue
                n_docs += 1
                if d.get("is_available"):
                    n_avail += 1
                    if d.get("id"):
                        docs_for_sample.append(dict(ruling=i, doc_id=d["id"], desc=desc[:80]))
        rows.append(dict(ruling=i, docket=r["docket"], cl_docket=r["cl_docket"], http=res.get("status"),
                         hits=len(body.get("results", []) or []), mismatched=mismatch, cert_docs=n_docs, available=n_avail))
        if len(rows) % 100 == 0:
            log(f"cert probe: {len(rows)} of {len(cafc)} rulings; calls {cl.calls}; {dict(cl.status)}")
    cl.save()
    rr = pd.DataFrame(rows)
    rr.to_csv(OUT / "cert_probe_rulings.csv", index=False)

    # Sample: one available document per ruling, up to SAMPLE rulings, parsed for parent names
    idx = edgar_index()
    seen, parsed = set(), []
    for d in docs_for_sample:
        if d["ruling"] in seen or len(seen) >= SAMPLE or time.time() - t0 > MAX_SECONDS:
            continue
        try:
            res = cl.get(f"/recap-documents/{d['doc_id']}/", {"fields": "plain_text,description"})
        except Throttled:
            stopped = True
            break
        seen.add(d["ruling"])
        text = ((res.get("body") or {}).get("plain_text")) or ""
        names = parent_names(text)
        listed = [n for n in names if normalise_v2(n) in idx]
        parsed.append(dict(ruling=d["ruling"], doc_id=d["doc_id"], http=res.get("status"), text_chars=len(text),
                           parent_section=bool(PARENT_HEAD.search(text)), names="|".join(names), listed="|".join(listed)))
    cl.save()
    pp = pd.DataFrame(parsed, columns=["ruling", "doc_id", "http", "text_chars", "parent_section", "names", "listed"])
    pp.to_csv(OUT / "cert_probe_parsed.csv", index=False)

    n = len(rr)
    with_cert = int((rr.get("cert_docs", pd.Series(dtype=int)).fillna(0) > 0).sum()) if n else 0
    with_avail = int((rr.get("available", pd.Series(dtype=int)).fillna(0) > 0).sum()) if n else 0
    lines = [
        "# Tier A probe: Federal Circuit certificates of interest (counts only, no prices)",
        "",
        f"Run {dt.datetime.utcnow():%Y-%m-%d %H:%M} UTC. CourtListener calls {cl.calls}; responses by status {dict(cl.status)}."
        + (" Stopped at the time limit; rerun to continue from the cache." if stopped else ""),
        "",
        "| Measure | Count |", "| --- | --- |",
        f"| Federal Circuit rulings with a company side | {len(cafc)} |",
        f"| Queried | {n} |",
        f"| With at least one certificate-type document in RECAP | {with_cert} |",
        f"| With at least one available as text | {with_avail} |",
        f"| Results discarded for docket mismatch | {int(rr.get('mismatched', pd.Series(dtype=int)).fillna(0).sum()) if n else 0} |",
        f"| Sample documents read | {len(pp)} |",
        f"| Sample: parent section found | {int(pp['parent_section'].sum()) if len(pp) else 0} |",
        f"| Sample: at least one parent name extracted | {int((pp['names'].fillna('') != '').sum()) if len(pp) else 0} |",
        f"| Sample: at least one extracted name matches a listed company | {int((pp['listed'].fillna('') != '').sum()) if len(pp) else 0} |",
        "",
        "Reading: coverage decides whether tier A can carry Moon-T on its own or only confirm tiers B1 and B2. Where",
        "RECAP lacks a certificate, PACER can supply it at US$0.10 a page; the budget allows about 60 to 150 a quarter free.",
    ]
    (OUT / "cert_probe_summary.md").write_text("\n".join(lines) + "\n")
    log("\n".join(lines))


if __name__ == "__main__":
    main()
