"""Listing-date check for the delisted matches (rule 16a in the Moon-T draft).

For each distinct delisted ticker in data/resolver/survivorship_matches.csv this asks EODHD for the daily history,
keeps ONLY the first and last trading dates, and discards every price in memory. No price, return or volume is
written, logged or summarised: Moon-T is not yet hashed and must not be informed by price data.

A delisted match counts only if the ruling date falls within [first trading date, last trading date].

Output: data/resolver/listing_dates.csv (ticker, first_date, last_date, status) and
        data/resolver/listing_dates_summary.md (counts only).
"""
import os, sys, time, json
import pandas as pd
import requests

OUT = "data/resolver"
KEY = os.environ.get("EODHD_API_KEY", "")
UA = {"User-Agent": "act-trigger research"}


def span(ticker):
    url = f"https://eodhd.com/api/eod/{ticker}.US"
    for attempt in range(4):
        try:
            r = requests.get(url, params={"api_token": KEY, "fmt": "json", "period": "d"}, headers=UA, timeout=60)
        except requests.RequestException:
            time.sleep(5 * (attempt + 1)); continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(10 * (attempt + 1)); continue
        if r.status_code != 200:
            return None, None, f"http {r.status_code}"
        try:
            rows = r.json()
        except ValueError:
            return None, None, "bad json"
        dates = [x.get("date") for x in rows if isinstance(x, dict) and x.get("date")]
        del rows  # prices discarded here
        if not dates:
            return None, None, "no history"
        return min(dates), max(dates), "ok"
    return None, None, "retries exhausted"


def main():
    if not KEY:
        sys.exit("EODHD_API_KEY missing")
    m = pd.read_csv(f"{OUT}/survivorship_matches.csv")
    tickers = sorted(set(m.delisted_match.dropna().astype(str)))
    recs = []
    for t in tickers:
        f, l, s = span(t)
        recs.append({"ticker": t, "first_date": f, "last_date": l, "status": s})
        time.sleep(0.2)
    d = pd.DataFrame(recs)
    d.to_csv(f"{OUT}/listing_dates.csv", index=False)

    j = m.merge(d, left_on="delisted_match", right_on="ticker", how="left")
    ok = j.status.eq("ok")
    inside = ok & (j.date >= j.first_date) & (j.date <= j.last_date)
    before = ok & (j.date < j.first_date)
    after = ok & (j.date > j.last_date)
    v = j[inside]
    lines = [
        "# Listing-date check on delisted matches (dates only; no prices kept)", "",
        f"Run {pd.Timestamp.utcnow():%Y-%m-%d %H:%M} UTC. Tickers queried: {len(d)}; "
        f"status: {d.status.value_counts().to_dict()}.", "",
        "| Measure | Sides | Rulings | Tickers |", "| --- | --- | --- | --- |",
        f"| Candidate delisted matches | {len(j)} | {j.ruling.nunique()} | {j.delisted_match.nunique()} |",
        f"| Ruling within trading window (valid) | {len(v)} | {v.ruling.nunique()} | {v.delisted_match.nunique()} |",
        f"| Ruling after last trading date (parent link applies instead) | {int(after.sum())} | | |",
        f"| Ruling before first trading date | {int(before.sum())} | | |",
        f"| No history returned | {int((~ok).sum())} | | |", "",
        f"Valid by court: {v.court.value_counts().to_dict()}; valid on or after 2023-01-01: "
        f"{int((v.date >= '2023-01-01').sum())}.", "",
        "Reading: sides ruled after delisting are not lost; under rule 16a they fall to the acquirer, which the "
        "parent tiers must supply.",
    ]
    open(f"{OUT}/listing_dates_summary.md", "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
