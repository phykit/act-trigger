"""Tier C: two blind AI coders name the US-listed ultimate parent of a party AS AT the ruling date.

Approved by the operator on 2026-11-28 with a hard spend cap of GBP 30 (enforced here in USD with conservative
per-token prices; the run stops before the cap). No prices or returns are shown to or asked of the models.

Phase 1, calibration (always runs first):
  positives  - sides whose parent is known from Exhibit 21 point-in-time (party_map_parent_pit.csv) or GLEIF (tier G);
  negatives  - sides whose GLEIF ultimate parent is known and not US-listed (expected answer: none).
  A coder's link is ACCEPTED only if both coders name the same ticker, that ticker's name matches a US line in
  EDGAR or EODHD, and EODHD shows the line trading on the ruling date.
  Gate: precision of accepted links on positives >= 0.90 AND false-link rate on negatives <= 0.10.
Phase 2, full run (only if the gate passes): company sides with no LEI or an ambiguous LEI.

Outputs (data/resolver/): tier_c_calibration.md, tier_c_links.csv, tier_c_summary.md, tier_c_responses.jsonl.
"""
from __future__ import annotations

import json, os, re, sys, time, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from appeals_common import normalise  # noqa: E402
import parents_extra as px  # noqa: E402  (listed_index, eod_span, covers; shares its cache)

OUT = Path("data/resolver")
KEY = os.environ.get("ANTHROPIC_API_KEY", "")
CODERS = {"A": "claude-sonnet-5-5", "B": "claude-haiku-5-5"}
# Conservative USD per million tokens (deliberately above list prices so the cap binds early).
PRICE = {"claude-sonnet-5-5": (5.0, 25.0), "claude-haiku-5-5": (1.5, 7.5)}
CAP_USD = float(os.environ.get("TIERC_CAP_USD", 36.0))          # about GBP 28 to 30
GATE_PRECISION, GATE_FALSE = 0.90, 0.10
N_POS, N_NEG = 250, 60

SYSTEM = """You identify corporate ownership for a pre-registered research study. You are given the name of a party to a US court case and the date of the ruling. Answer: as at that date, which company listed on a US exchange (NYSE, Nasdaq, NYSE American, or a US OTC line such as an ADR) was the party itself or its ultimate parent?
Rules: answer as at the ruling date, not today (account for acquisitions, spin-offs and renamings before or after it). If the party was itself listed, give its own ticker. If it was owned by a private company, a mutual, a government, or a company with no US line, or you do not know, answer null. Do not guess. You have no market data and must not use any knowledge of share-price movements.
Return only JSON: {"parent": <name or null>, "ticker": <US ticker as at the date or null>, "relation": "self"|"subsidiary"|"none", "confidence": "high"|"medium"|"low"}"""

spent = 0.0
lock = threading.Lock()
responses = []


def ask(model: str, name: str, date: str, court: str) -> dict:
    global spent
    with lock:
        if spent >= CAP_USD - 0.5:
            return {"error": "cap"}
    court_s = "US Supreme Court" if court == "scotus" else "US Court of Appeals for the Federal Circuit"
    body = dict(model=model, max_tokens=200, system=SYSTEM,
                messages=[{"role": "user", "content": f"Party: {name}\nCourt: {court_s}\nRuling date: {date}"}])
    for attempt in range(5):
        try:
            r = requests.post("https://api.anthropic.com/v1/messages", json=body, timeout=120,
                              headers={"x-api-key": KEY, "anthropic-version": "2023-06-01",
                                       "content-type": "application/json"})
        except requests.RequestException:
            time.sleep(5 * (attempt + 1)); continue
        if r.status_code in (429, 529) or r.status_code >= 500:
            time.sleep(10 * (attempt + 1)); continue
        if r.status_code != 200:
            return {"error": f"http {r.status_code}"}
        j = r.json()
        u = j.get("usage", {})
        pin, pout = PRICE[model]
        with lock:
            spent += u.get("input_tokens", 0) * pin / 1e6 + u.get("output_tokens", 0) * pout / 1e6
        txt = "".join(c.get("text", "") for c in j.get("content", []) if c.get("type") == "text")
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            return json.loads(m.group(0)) if m else {"error": "no json"}
        except ValueError:
            return {"error": "bad json"}
    return {"error": "retries"}


def code(items):
    """items: list of dicts with name, date, court. Returns list with answers from both coders."""
    def one(it):
        a = ask(CODERS["A"], it["name"], it["date"], it["court"])
        b = ask(CODERS["B"], it["name"], it["date"], it["court"])
        rec = {**it, "A": a, "B": b}
        with lock:
            responses.append(rec)
        return rec
    with ThreadPoolExecutor(max_workers=4) as ex:
        return list(ex.map(one, items))


def tick(ans):
    t = ans.get("ticker") if isinstance(ans, dict) else None
    return re.sub(r"[^A-Z0-9.\-]", "", t.upper()) if isinstance(t, str) and t.strip() else None


def accept(rec, idx_tickers):
    """Accepted ticker or None: both coders agree, ticker is a known US line, and it traded on the ruling date."""
    ta, tb = tick(rec["A"]), tick(rec["B"])
    if not ta or ta != tb:
        return None
    if ta.replace(".", "-") not in idx_tickers and ta not in idx_tickers:
        return None
    return ta if px.covers(px.eod_span(ta.replace(".", "-")), rec["date"]) else None


def main():
    if not KEY:
        sys.exit("ANTHROPIC_API_KEY missing")
    idx = px.listed_index()
    idx_tickers = set(idx.values())
    rs = pd.read_csv(OUT / "resolved_sides.csv", dtype=str)
    pit = pd.read_csv("data/appeals/party_map_parent_pit.csv", dtype=str)
    uni = pd.read_csv("data/appeals/universe.csv", dtype=str)
    uni = uni.reset_index().rename(columns={"index": "ruling"})   # ruling id = row number in universe.csv
    uni["ruling"] = uni["ruling"].astype(str)
    pit = pit.merge(uni[["ruling", "date", "court"]], on="ruling", how="left")

    # ---------------- calibration
    pos = pd.concat([pit.rename(columns={"title": "gold_name"})[["ruling", "name", "date", "court", "ticker", "gold_name"]],
                     rs[rs.tier.eq("G")].rename(columns={"parent": "gold_name"})[["ruling", "name", "date", "court", "ticker", "gold_name"]]]
                    ).dropna(subset=["ticker"])
    pos = pos.drop_duplicates("name").sample(min(N_POS, len(pos)), random_state=20261128)
    neg = rs[rs.tier.eq("parent not US-listed")].drop_duplicates("name")
    neg = neg.sample(min(N_NEG, len(neg)), random_state=20261128)
    items = [dict(set="pos", gold=r.ticker, gold_name=r.gold_name, name=r.name, date=str(r.date)[:10], court=r.court) for r in pos.itertuples()] + \
            [dict(set="neg", gold=None, name=r.name, date=str(r.date)[:10], court=r.court) for r in neg.itertuples()]
    cal = code(items)
    for rec in cal:
        rec["accepted"] = accept(rec, idx_tickers)
    P = [r for r in cal if r["set"] == "pos"]
    N = [r for r in cal if r["set"] == "neg"]
    acc_p = [r for r in P if r["accepted"]]
    def right(r, t):
        same_t = t and t.replace(".", "-") == str(r["gold"]).replace(".", "-")
        same_n = normalise(str((r["A"] or {}).get("parent") or "")) == normalise(str(r.get("gold_name") or "")) != ""
        return bool(same_t or (t and same_n))      # historic ticker for the same parent (e.g. GOOG before GOOGL) counts
    correct = [r for r in acc_p if right(r, r["accepted"])]
    precision = len(correct) / len(acc_p) if acc_p else 0.0
    coverage = len(correct) / len(P) if P else 0.0
    false_rate = sum(1 for r in N if r["accepted"]) / len(N) if N else 1.0
    single = {k: sum(1 for r in P if tick(r[k]) and tick(r[k]).replace(".", "-") == str(r["gold"]).replace(".", "-")) / max(1, len(P))
              for k in CODERS}   # ticker-exact, so a lower bound
    passed = precision >= GATE_PRECISION and false_rate <= GATE_FALSE
    cal_md = ["# Tier C calibration", "",
              f"Coders: A = {CODERS['A']}, B = {CODERS['B']} (blind to each other). Spend so far: ${spent:.2f} (cap ${CAP_USD:.0f}).", "",
              "| Measure | Value |", "| --- | --- |",
              f"| Positives (known listed parent) | {len(P)} |",
              f"| Accepted links on positives | {len(acc_p)} |",
              f"| Correct among accepted (precision) | {precision:.3f} (gate >= {GATE_PRECISION}) |",
              f"| Coverage (correct / positives) | {coverage:.3f} |",
              f"| Coder A alone correct | {single['A']:.3f} |",
              f"| Coder B alone correct | {single['B']:.3f} |",
              f"| Negatives (parent known, not US-listed) | {len(N)} |",
              f"| False links on negatives | {false_rate:.3f} (gate <= {GATE_FALSE}) |",
              f"| Call errors (A, B) | {sum(1 for r in cal if 'error' in (r['A'] or {}))}, {sum(1 for r in cal if 'error' in (r['B'] or {}))}: "
              f"{sorted({str((r['A'] or {}).get('error')) for r in cal if 'error' in (r['A'] or {})} | {str((r['B'] or {}).get('error')) for r in cal if 'error' in (r['B'] or {})})[:5]} |", "",
              f"Gate: {'PASSED - full run proceeds' if passed else 'FAILED - Tier C dropped; no full run'}.", "",
              "Wrong accepted links (name, gold, accepted): " +
              "; ".join(f"{r['name'][:50]} ({r['gold']} vs {r['accepted']})" for r in acc_p if r not in correct)[:3000]]
    (OUT / "tier_c_calibration.md").write_text("\n".join(cal_md) + "\n")
    print("\n".join(cal_md))

    links = []
    if passed:
        pool = rs[rs.tier.isin(["no LEI", "LEI ambiguous"])].copy()
        pool["year"] = pool.date.str[:4]
        uniq = pool.drop_duplicates(["name", "year"])
        items = [dict(set="full", gold=None, name=r.name, date=str(r.date)[:10], court=r.court) for r in uniq.itertuples()]
        recs = {}
        for i in range(0, len(items), 200):
            if spent >= CAP_USD - 0.5:
                break
            for rec in code(items[i:i + 200]):
                recs[(rec["name"], rec["date"][:4])] = rec
            px.save()
        for r in pool.itertuples():
            rec = recs.get((r.name, str(r.date)[:4]))
            if not rec:
                continue
            ok = accept({**rec, "date": str(r.date)[:10]}, idx_tickers)
            links.append(dict(ruling=r.ruling, court=r.court, date=r.date, side=r.side, name=r.name,
                              ticker_A=tick(rec["A"]), ticker_B=tick(rec["B"]), accepted=ok,
                              parent=(rec["A"] or {}).get("parent") if ok else None))
    d = pd.DataFrame(links)
    d.to_csv(OUT / "tier_c_links.csv", index=False)
    with open(OUT / "tier_c_responses.jsonl", "w") as f:
        for rec in responses:
            f.write(json.dumps(rec, default=str) + "\n")
    px.save()
    summ = ["# Tier C full run (counts only)", "", f"Total spend: ${spent:.2f} of cap ${CAP_USD:.0f}."]
    if len(d):
        v = d[d.accepted.notna()]
        summ += ["", "| Measure | Sides | Rulings | Tickers |", "| --- | --- | --- | --- |",
                 f"| Sides coded | {len(d)} | {d.ruling.nunique()} | |",
                 f"| Accepted (both agree, US line trading on ruling date) | {len(v)} | {v.ruling.nunique()} | {v.accepted.nunique()} |",
                 "", f"Accepted by court: {v.court.value_counts().to_dict()}; on or after 2023-01-01: "
                     f"{int((v.date >= '2023-01-01').sum())}.",
                 "Most frequent: " + "; ".join(f"{k} ({n})" for k, n in v.accepted.value_counts().head(15).items())]
    else:
        summ.append("No full run (gate failed or cap reached during calibration).")
    (OUT / "tier_c_summary.md").write_text("\n".join(summ) + "\n")
    print("\n".join(summ))


if __name__ == "__main__":
    main()
