"""Tier C retry: re-ask only the answers that failed to parse in the 28 November run, with forced structured output.

Approved by the operator on 28 November 2026 within the original GBP 30 cap; the first run spent US$28.45 of the
US$36 ceiling, so this run stops at US$7.00. Same prompt, same coders, same acceptance rule (both coders name the
same ticker, the ticker is a known US line, and the line traded on the ruling date). The only change is that answers
are returned through a forced tool call, so they always parse; a model that does not know returns null.

Order (each stage only while budget remains):
  1. Calibration items whose answer failed (both sets), so the new format is checked against known parents first.
  2. Full-run items where one coder named a ticker and the other's answer failed (only these can become agreements).
  3. Full-run items where both failed: coder A first, coder B only if A names a ticker.
Retried links are accepted only if precision on the retried calibration positives is at least 0.90 and false links
on retried negatives are at most 0.10.

Outputs: data/resolver/tier_c_retry_responses.jsonl, tier_c_retry_links.csv, tier_c_retry_summary.md.
"""
from __future__ import annotations

import json, os, re, sys, time, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tier_c as tc  # noqa: E402  (SYSTEM, CODERS, PRICE, tick, accept)
import parents_extra as px  # noqa: E402
from appeals_common import normalise  # noqa: E402

OUT = Path("data/resolver")
KEY = os.environ.get("ANTHROPIC_API_KEY", "")
CAP = float(os.environ.get("TIERC_RETRY_CAP_USD", 7.0))
TOOL = {"name": "record_parent", "description": "Record the US-listed party or ultimate parent as at the ruling date.",
        "input_schema": {"type": "object", "properties": {
            "parent": {"type": ["string", "null"]}, "ticker": {"type": ["string", "null"]},
            "relation": {"type": "string", "enum": ["self", "subsidiary", "none"]},
            "confidence": {"type": "string", "enum": ["high", "medium", "low"]}},
            "required": ["parent", "ticker", "relation", "confidence"]}}
spent = 0.0
lock = threading.Lock()


def ask(model, name, date, court):
    global spent
    with lock:
        if spent >= CAP:
            return {"error": "cap"}
    court_s = "US Supreme Court" if court == "scotus" else "US Court of Appeals for the Federal Circuit"
    body = dict(model=model, max_tokens=300, system=tc.SYSTEM, tools=[TOOL],
                tool_choice={"type": "tool", "name": "record_parent"},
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
            return {"error": f"http {r.status_code}", "detail": r.text[:200]}
        j = r.json()
        u = j.get("usage", {})
        pin, pout = tc.PRICE[model]
        with lock:
            spent += u.get("input_tokens", 0) * pin / 1e6 + u.get("output_tokens", 0) * pout / 1e6
        for c in j.get("content", []):
            if c.get("type") == "tool_use":
                return c.get("input") or {}
        return {"error": "no tool call"}
    return {"error": "retries"}


def run(jobs):
    """jobs: list of (rec, coder). Fills rec[coder] in place."""
    def one(job):
        rec, k = job
        rec[k] = ask(tc.CODERS[k], rec["name"], rec["date"], rec["court"])
        rec.setdefault("retried", []).append(k)
    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(one, jobs))


def main():
    if not KEY:
        sys.exit("ANTHROPIC_API_KEY missing")
    recs = [json.loads(l) for l in open(OUT / "tier_c_responses.jsonl")]
    err = lambda a: isinstance(a, dict) and "error" in a
    idx_tickers = set(px.listed_index().values())

    # Stage 1: calibration failures
    cal = [r for r in recs if r["set"] in ("pos", "neg") and (err(r["A"]) or err(r["B"]))]
    run([(r, k) for r in cal for k in "AB" if err(r[k])])
    P = [r for r in cal if r["set"] == "pos"]
    N = [r for r in cal if r["set"] == "neg"]
    for r in cal:
        r["accepted"] = tc.accept(r, idx_tickers)
    accP = [r for r in P if r["accepted"]]
    right = [r for r in accP if r["accepted"].replace(".", "-") == str(r["gold"]).replace(".", "-")
             or normalise(str((r["A"] or {}).get("parent") or "")) == normalise(str(r.get("gold_name") or "")) != ""]
    precision = len(right) / len(accP) if accP else 0.0
    false_rate = sum(1 for r in N if r["accepted"]) / len(N) if N else 0.0
    gate = precision >= 0.90 and false_rate <= 0.10 and len(accP) >= 10
    px.save()

    # Stages 2 and 3: full-run failures
    full = [r for r in recs if r["set"] == "full"]
    stage2 = [(r, "B") for r in full if err(r["B"]) and tc.tick(r["A"])] + \
             [(r, "A") for r in full if err(r["A"]) and tc.tick(r["B"])]
    run(stage2)
    both = [r for r in full if err(r["A"]) and err(r["B"])]
    for i in range(0, len(both), 100):
        if spent >= CAP:
            break
        chunk = both[i:i + 100]
        run([(r, "A") for r in chunk])
        run([(r, "B") for r in chunk if tc.tick(r["A"])])
        px.save()

    retried = [r for r in full if r.get("retried")]
    with open(OUT / "tier_c_retry_responses.jsonl", "w") as f:
        for r in cal + retried:
            f.write(json.dumps(r, default=str) + "\n")

    # Map retried full-run answers back to every side with that name and year
    rs = pd.read_csv(OUT / "resolved_sides.csv", dtype=str)
    pool = rs[rs.tier.isin(["no LEI", "LEI ambiguous"])].copy()
    by = {(r["name"], r["date"][:4]): r for r in retried}
    links = []
    for s in pool.itertuples():
        r = by.get((s.name, str(s.date)[:4]))
        if not r:
            continue
        ok = tc.accept({**r, "date": str(s.date)[:10]}, idx_tickers) if gate else None
        links.append(dict(ruling=s.ruling, court=s.court, date=s.date, side=s.side, name=s.name,
                          ticker_A=tc.tick(r["A"]), ticker_B=tc.tick(r["B"]), accepted=ok,
                          parent=(r["A"] or {}).get("parent") if ok else None))
    px.save()
    d = pd.DataFrame(links, columns=["ruling", "court", "date", "side", "name", "ticker_A", "ticker_B", "accepted", "parent"])
    d.to_csv(OUT / "tier_c_retry_links.csv", index=False)
    v = d[d.accepted.notna()]
    errs = sum(1 for r in cal + retried for k in set(r.get("retried", [])) if err(r[k]))
    lines = ["# Tier C retry (forced structured output), counts only", "",
             f"Spend this run: ${spent:.2f} (cap ${CAP:.2f}; total with the first run about ${28.45 + spent:.2f} of $36).",
             f"Answers still failing after retry: {errs}.", "",
             "| Calibration check on retried items | Value |", "| --- | --- |",
             f"| Retried positives / accepted / correct | {len(P)} / {len(accP)} / {len(right)} |",
             f"| Precision of accepted links | {precision:.3f} (gate >= 0.90, and at least 10 accepted) |",
             f"| Retried negatives / false-link rate | {len(N)} / {false_rate:.3f} (gate <= 0.10) |",
             f"| Gate | {'PASSED: retried links accepted' if gate else 'FAILED: retried links not used'} |", "",
             "| Full run | Count |", "| --- | --- |",
             f"| Stage 2 re-asks (other coder named a ticker) | {len(stage2)} |",
             f"| Stage 3 items where both had failed | {len(both)} |",
             f"| Sides covered by retried answers | {len(d)} |",
             f"| New accepted sides | {len(v)} (rulings {v.ruling.nunique() if len(v) else 0}, tickers {v.accepted.nunique() if len(v) else 0}) |"]
    if len(v):
        lines += ["", f"New accepted by court: {v.court.value_counts().to_dict()}; on or after 2023-01-01: "
                      f"{int((v.date >= '2023-01-01').sum())}.",
                  "Most frequent: " + "; ".join(f"{k} ({n})" for k, n in v.accepted.value_counts().head(15).items())]
    (OUT / "tier_c_retry_summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
