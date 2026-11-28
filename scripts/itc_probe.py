"""ITC Section 337 ("Tariff") counts-only probe. No prices are fetched or read.

Source: the USITC Investigations Database System bulk file https://ids.usitc.gov/investigations.json (public domain).
Events per Unfair Imports investigation:
  ID  - the ALJ's initial determination on the merits (violation or no violation), and
  FD  - the Commission's final determination on the merits (Violation or No Violation),
each with the target date where the record carries one (the date is then known before the event).
Parties: complainants and respondents still in the investigation on the event date.

Resolution to a listed line (counts only):
  N  - normalised name equals a listed line's name (EDGAR, or EODHD lists for US, LSE, Korea, Japan, Hong Kong,
       Taiwan, Shanghai, Shenzhen, Xetra, Euronext Paris and Amsterdam, SIX), and the line traded on the event date;
  G  - otherwise GLEIF ultimate (else direct) parent, whose name equals a listed line that traded on the event date.
EODHD history is read for first and last dates only; prices are discarded in memory.

Outputs (data/itc/): events.csv, parties_resolved.csv, itc_probe_summary.md. The 37 MB source is not committed.
"""
from __future__ import annotations

import json, os, re, sys, time
from collections import Counter
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from resolver import Gleif, gleif_entity, gleif_parent, normalise_v2, kind_of  # noqa: E402

OUT = Path("data/itc"); OUT.mkdir(parents=True, exist_ok=True)
RES = Path("data/resolver")
UA = {"User-Agent": "act-trigger research"}
KEY = os.environ.get("EODHD_API_KEY", "")
EXCH = ["US", "LSE", "KO", "KQ", "TSE", "HK", "TW", "SHG", "SHE", "XETRA", "PA", "AS", "SW"]
MAX_SECONDS = float(os.environ.get("ITC_MAX_SECONDS", 2.5 * 3600))
T0 = time.time()
SPAN_CACHE = OUT / "span_cache.json"
spans: dict = json.loads(SPAN_CACHE.read_text()) if SPAN_CACHE.exists() else {}


def d(v):
    """IDS dates come as 'MM-DD-YYYY' or {'date': ISO}; return 'YYYY-MM-DD' or None."""
    if isinstance(v, dict):
        v = v.get("date")
    if not isinstance(v, str) or not v.strip():
        return None
    m = re.match(r"^(\d{2})-(\d{2})-(\d{4})$", v.strip())
    if m:
        return f"{m.group(3)}-{m.group(1)}-{m.group(2)}"
    return v[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", v) else None


def name_of(x):
    return x.get("Name") or x.get("name") if isinstance(x, dict) else None


def load_ids():
    path = OUT / "investigations.json"
    if not path.exists():
        r = requests.get("https://ids.usitc.gov/investigations.json", headers=UA, timeout=300)
        r.raise_for_status()
        path.write_bytes(r.content)
    return json.loads(path.read_text())["data"]


def listed_index():
    """normalised name -> list of (code, exchange)."""
    idx: dict[str, list] = {}
    e = pd.read_csv("data/appeals/edgar_company_tickers.csv", dtype=str)
    for r in e.itertuples():
        if isinstance(r.ticker, str) and isinstance(r.title, str):   # some EDGAR rows have no ticker
            idx.setdefault(normalise_v2(r.title), []).append((r.ticker.replace(".", "-"), "US"))
    for ex in EXCH:
        for kind in ("", "&delisted=1"):
            f = OUT / f"eodhd_{ex}{'_delisted' if kind else ''}.csv"
            if not f.exists():
                try:
                    r = requests.get(f"https://eodhd.com/api/exchange-symbol-list/{ex}?api_token={KEY}&fmt=csv{kind}",
                                     headers=UA, timeout=120)
                    f.write_text(r.text if r.status_code == 200 else "")
                except requests.RequestException:
                    f.write_text("")
            try:
                t = pd.read_csv(f, dtype=str)
            except Exception:
                continue
            if "Type" in t:
                t = t[t["Type"].fillna("").str.contains("Common Stock|ADR|Depositary|Preferred", case=False)]
            for r in t.itertuples():
                n, c = getattr(r, "Name", None), getattr(r, "Code", None)
                if isinstance(n, str) and isinstance(c, str):
                    idx.setdefault(normalise_v2(n), []).append((c, ex))
    return idx


def span(code, ex):
    k = f"{code}.{ex}"
    if k in spans:
        return spans[k]
    out = [None, None]
    for attempt in range(3):
        try:
            r = requests.get(f"https://eodhd.com/api/eod/{k}", params={"api_token": KEY, "fmt": "json"},
                             headers=UA, timeout=60)
        except requests.RequestException:
            time.sleep(5); continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(10 * (attempt + 1)); continue
        if r.status_code == 200:
            try:
                ds = [x["date"] for x in r.json() if isinstance(x, dict) and x.get("date")]
                if ds:
                    out = [min(ds), max(ds)]
            except ValueError:
                pass
        break
    spans[k] = out
    return out


def live_line(lines, day):
    """First (code, exchange) whose trading window covers day; US lines first."""
    for code, ex in sorted(lines, key=lambda z: z[1] != "US"):
        a, b = span(code, ex)
        if a and b and a <= day <= b:
            return code, ex
    return None


def main():
    if not KEY:
        sys.exit("EODHD_API_KEY missing")
    data = load_ids()
    u = [x for x in data if name_of(x.get("Investigation Type")) == "Unfair Imports"]
    events = []
    for x in u:
        num = x.get("Investigation Number")
        fdt = (x.get("Final Determination Type") or {}).get("finalDeterminationType")
        idt = name_of(x.get("Initial Determination Type"))
        tgt = d(x.get("Target Date"))
        if d(x.get("Initial Determination Date")) and idt and re.search(r"violation", idt, re.I):
            events.append(dict(inv=num, kind="ID", date=d(x["Initial Determination Date"]), outcome=idt,
                               target=None, known_ahead=bool(d(x.get("Date ALJ Issued Target Date Order")))))
        if d(x.get("Final Determination Date")) and fdt in ("Violation", "No Violation"):
            events.append(dict(inv=num, kind="FD", date=d(x["Final Determination Date"]), outcome=fdt,
                               target=tgt, known_ahead=bool(tgt)))
    ev = pd.DataFrame(events)
    ev.to_csv(OUT / "events.csv", index=False)

    parts = {x.get("Investigation Number"): x.get("Participants") or [] for x in u}
    idx = listed_index()
    g = Gleif(RES / "gleif_cache.json")
    rows, done = [], {}
    stopped = False
    for e in ev.itertuples():
        for p in parts.get(e.inv, []):
            role = name_of(p.get("Participant Type"))
            if role not in ("Complainant", "Respondent"):
                continue
            nm = (p.get("Participant") or {}).get("Name") or ""
            inact = d(p.get("Inactive Date"))
            if inact and inact < e.date:           # left the investigation before the event (settled, withdrew)
                continue
            if time.time() - T0 > MAX_SECONDS:
                stopped = True
                break
            key = (nm, e.date)
            if key not in done:
                tier, code, ex, parent = None, None, None, None
                hit = live_line(idx.get(normalise_v2(nm), []), e.date) if normalise_v2(nm) else None
                if hit:
                    tier, (code, ex) = "N", hit
                elif kind_of(nm) == "company":
                    ent = gleif_entity(g, nm)
                    if ent and ent.get("status") == "found":
                        par = gleif_parent(g, ent["lei"])
                        if par and par.get("name") and (not par.get("start") or par["start"] <= e.date):
                            hit = live_line(idx.get(normalise_v2(par["name"]), []), e.date)
                            if hit:
                                tier, (code, ex), parent = "G", hit, par["name"]
                done[key] = (tier, code, ex, parent)
            tier, code, ex, parent = done[key]
            rows.append(dict(inv=e.inv, kind=e.kind, date=e.date, outcome=e.outcome, known_ahead=e.known_ahead,
                             role=role, name=nm, tier=tier, code=code, exchange=ex, parent=parent))
        if stopped:
            break
    g.save()
    SPAN_CACHE.write_text(json.dumps(spans))
    r = pd.DataFrame(rows)
    r.to_csv(OUT / "parties_resolved.csv", index=False)

    m = r[r.tier.notna()] if len(r) else r
    ev["year"] = ev.date.str[:4]
    lines = ["# ITC Section 337 (Tariff): counts only, no prices", "",
             f"Run {pd.Timestamp.utcnow():%Y-%m-%d %H:%M} UTC; {'STOPPED AT TIME LIMIT; ' if stopped else ''}"
             f"GLEIF calls {g.calls}, statuses {dict(g.status)}.", "",
             f"Unfair Imports investigations in IDS: {len(u)}. Merits events: {len(ev)} "
             f"(ID {int((ev.kind == 'ID').sum())}, FD {int((ev.kind == 'FD').sum())}); "
             f"FD with a published target date: {int(ev[ev.kind == 'FD'].known_ahead.sum())}.", "",
             "FD outcomes: " + str(ev[ev.kind == "FD"].outcome.value_counts().to_dict()), "",
             "| Measure | Party-events | Events | Investigations | Lines |", "| --- | --- | --- | --- | --- |",
             f"| Complainant or respondent on the event date | {len(r)} | {r[['inv','kind']].drop_duplicates().shape[0] if len(r) else 0} | {r.inv.nunique() if len(r) else 0} | |"]
    if len(m):
        for t in ("N", "G"):
            s = m[m.tier == t]
            lines.append(f"| Matched, tier {t} | {len(s)} | {s[['inv','kind']].drop_duplicates().shape[0]} | {s.inv.nunique()} | {s.code.nunique()} |")
        lines.append(f"| Matched, all | {len(m)} | {m[['inv','kind']].drop_duplicates().shape[0]} | {m.inv.nunique()} | {m.code.nunique()} |")
        lines += ["", "Matched by event kind and role: " + str(m.groupby(['kind', 'role']).size().to_dict()),
                  "Matched by exchange: " + str(m.exchange.value_counts().to_dict()),
                  "Matched FD party-events with target date known ahead: " + str(int(m[(m.kind == 'FD')].known_ahead.sum())),
                  "Matched party-events by year: " + str(m.date.str[:4].value_counts().sort_index().to_dict()),
                  "Most frequent: " + "; ".join(f"{k} ({n})" for k, n in m.code.value_counts().head(20).items())]
    lines += ["", "Reading: candidate events, not reacting events. At Earth's 6 per cent reaction rate, about 2,500 matched "
                  "party-events are needed for n* of about 150; ITC events are added to that pool only under their own "
                  "hashed specification."]
    (OUT / "itc_probe_summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
