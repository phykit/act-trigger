"""Project Moon-T: the parent channel, tested as a trade net of costs (draft docs/drafts/moon_t_prereg_DRAFT.md;
prereg/moon_t_prereg.md once frozen).

Two stages, run as separate invocations so that n* is recorded before any event return is read (rule 16):

  python scripts/moon_t.py nstar   reference dispersion D (rule 13) and n* (rule 16) -> data/moon_t/nstar.json
  python scripts/moon_t.py run     events, costs, statistics and variants -> results/moon_t_result_<date>.md

Both stages refuse to run on real data unless prereg/moon_t_prereg.md exists; `run` also refuses unless
data/moon_t/nstar.json was written against the same specification hash.

Input contract, data/moon_t/sides.csv (built from the resolver outputs once the eligible count is settled;
nothing in this script resolves parties):
  forum            scotus | cafc | itc_id | itc_fd | ptab
  ruling           ruling identifier, unique within forum (ITC: "<inv>:<ID|FD>")
  inv              ITC investigation number (blank for other forums); used for bootstrap clusters (rule 14)
  date             decision date (YYYY-MM-DD); day 0 is the first trading day on or after it
  side             party side
  name             party name as in the source
  tier             direct | A | B1 | B2 | C (rule 4; direct = the party is itself a listed issuer)
  ticker           EODHD US code of the line traded
  cik              SEC CIK of the issuer of that line, for the earnings screen (blank if none)
  fallback_ticker  parent line (B1 or B2) used under rule 16a when `ticker` is a delisted line without history
  fallback_cik     CIK of the fallback line
  link_dated       True unless the link is a GLEIF link without a relationship start date (rule 4, B2)

Environment: EODHD_API_KEY (prices), DATABENTO_API_KEY (quoted-spread variant), SEC_CONTACT (EDGAR),
DATABENTO_MAX_USD (variant spend cap, default 20). RULINGS_SELFTEST=1 runs on synthetic sides and prices,
asserts the pipeline's checks and writes nothing under data/ or results/.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from appeals_common import ROOT, SELFTEST, earnings_dates, log, near_earnings, result_path, rolling_ar  # noqa: E402
import cost_gate  # noqa: E402

# ----------------------------------------------------------------------------- constants (draft rule numbers)

SPEC = ROOT / "prereg" / "moon_t_prereg.md"
DRAFT = ROOT / "docs" / "drafts" / "moon_t_prereg_DRAFT.md"
SCRATCH = Path(os.environ.get("RULINGS_SCRATCH", tempfile.gettempdir())) / "moon_t_selftest"
DATA = (SCRATCH if SELFTEST else ROOT / "data" / "moon_t")
SIDES = DATA / "sides.csv"
NSTAR = DATA / "nstar.json"
EOD_CACHE = DATA / "eod"
QUOTE_CACHE = DATA / "quotes.json"

MOON_CAL = ROOT / "results" / "moon_result_2026-10-30_4.events.csv"
EARTH_CAL = [ROOT / "results" / "earth_v2_result_2026-10-31.events.csv",
             ROOT / "results" / "earth_v2_result_2026-10-31.parent_events.csv"]

HOLDOUT_START = dt.date(2023, 1, 1)          # rule 3
REACT_Z, CALM, OVERLAP, HOLD = 2.0, 0.02, 6, 5   # rule 9 and 8, as Tide
HISTORY = 260                                 # rule 16a
CTRL_SPAN, CTRL_GAP = 252, 10                 # rule 13, as Tide item 6
DELTA = 0.25                                  # operator input 1
Z_A, Z_B = 1.645, 0.842                       # rule 16
DRAWS, SEED = 10_000, 20261128                # rule 14
ALPHA_FIRST = 0.025                           # rule 15: Moon-T run before Tide
TIER_RANK = {"direct": 0, "A": 1, "B1": 2, "B2": 3, "C": 4}
ITC_REVIEW_DAYS = 60                          # rule 20 variant
DATABENTO_FROM = dt.date(2018, 5, 1)
DATABENTO_CAP = float(os.environ.get("DATABENTO_MAX_USD", "20"))
NY = ZoneInfo("America/New_York")


def fmt(x) -> str:
    return "n/a" if x is None or not np.isfinite(x) else f"{x:+.3f}"


def pct(x) -> str:
    return "n/a" if x is None or not np.isfinite(x) else f"{100 * x:+.2f}%"


def spec_sha() -> str:
    p = SPEC if SPEC.exists() else DRAFT
    return hashlib.sha256(p.read_bytes()).hexdigest()


def require_frozen() -> None:
    if SELFTEST:
        return
    if not SPEC.exists():
        sys.exit("prereg/moon_t_prereg.md does not exist: Moon-T is a draft and nothing under it may be run")
    if not SIDES.exists():
        sys.exit("data/moon_t/sides.csv does not exist: build the eligible sides before running")


# ----------------------------------------------------------------------------- sides and rule 4 to 8

def load_sides() -> pd.DataFrame:
    s = pd.read_csv(SIDES, dtype=str, keep_default_na=False)
    s["date"] = pd.to_datetime(s["date"]).dt.date
    s["link_dated"] = s["link_dated"].str.lower().isin(["true", "1", "yes"])
    bad = set(s["tier"]) - set(TIER_RANK)
    if bad:
        sys.exit(f"unknown tiers in sides.csv: {sorted(bad)}")
    return s


def resolve_tiers(s: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Rule 5: per named party, the highest tier wins; disagreements (different lines) are counted."""
    s = s.assign(rank=s["tier"].map(TIER_RANK))
    key = ["forum", "ruling", "side", "name"]
    dis = int((s.groupby(key)["ticker"].nunique() > 1).sum())
    out = s.sort_values("rank").drop_duplicates(key, keep="first").drop(columns="rank")
    return out.reset_index(drop=True), {"named parties with tiers naming different lines (highest tier kept)": dis}


def calibration_set() -> set[tuple[str, dt.date]]:
    """Rule 6: Moon run 4's 37 events and Earth v2's reacting events, both arms."""
    if SELFTEST:
        return set()
    cal = set()
    m = pd.read_csv(MOON_CAL)
    m = m[m["status"] == "ok"]
    cal |= {(str(t), pd.Timestamp(d).date()) for t, d in zip(m["ticker"], m["date"])}
    for f in EARTH_CAL:
        e = pd.read_csv(f)
        e = e[e["reacting"].astype(str) == "True"]
        cal |= {(str(t), pd.Timestamp(d).date()) for t, d in zip(e["ticker"], e["date"])}
    return cal


# ----------------------------------------------------------------------------- prices (EODHD, rule 7)

def eod_history(ticker: str) -> pd.DataFrame:
    EOD_CACHE.mkdir(parents=True, exist_ok=True)
    f = EOD_CACHE / f"{ticker}.csv.gz"
    if f.exists():
        return pd.read_csv(f, index_col=0, parse_dates=True)
    key = os.environ.get("EODHD_API_KEY", "")
    if not key:
        sys.exit("EODHD_API_KEY is not set")
    for attempt in range(4):
        try:
            r = requests.get(f"https://eodhd.com/api/eod/{ticker}.US",
                             params={"api_token": key, "fmt": "json", "period": "d", "from": "2003-01-01"}, timeout=60)
            if r.status_code == 404:
                df = pd.DataFrame(columns=["close", "high", "low"])
                break
            r.raise_for_status()
            j = r.json()
            df = pd.DataFrame(j)
            if df.empty:
                df = pd.DataFrame(columns=["close", "high", "low"])
                break
            df.index = pd.to_datetime(df["date"])
            f_adj = (df["adjusted_close"] / df["close"]).replace([np.inf, -np.inf], np.nan)
            df = pd.DataFrame({"close": df["adjusted_close"], "high": df["high"] * f_adj, "low": df["low"] * f_adj})
            break
        except Exception as exc:  # noqa: BLE001
            log(f"EODHD {ticker} attempt {attempt}: {str(exc)[:80]}")
            time.sleep(3 * (attempt + 1))
    else:
        df = pd.DataFrame(columns=["close", "high", "low"])
    df = df.dropna()
    df.to_csv(f, compression="gzip")
    return df


SYN: dict[str, pd.DataFrame] = {}


def price_panel(tickers: list[str]) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """Adjusted closes (date x ticker, SPY included) and high/low frames for the cost gate."""
    hist = {}
    for t in sorted(set(tickers) | {"SPY"}):
        hist[t] = SYN[t] if SELFTEST else eod_history(t)
    px = pd.DataFrame({t: h["close"] for t, h in hist.items() if len(h)}).sort_index()
    hl = {t: h.rename(columns={"high": "High", "low": "Low"})[["High", "Low"]] for t, h in hist.items() if len(h)}
    return px, hl


def lagged_beta(px: pd.DataFrame, win: int = 250) -> pd.DataFrame:
    r = np.log(px).diff()
    rm = r["SPY"]
    var = rm.rolling(win, min_periods=200).var()
    return pd.DataFrame({t: (r[t].rolling(win, min_periods=200).cov(rm) / var).shift(1)
                         for t in r.columns if t != "SPY"})


# ----------------------------------------------------------------------------- event positions (no returns)

def place_events(s: pd.DataFrame, px: pd.DataFrame, shift_days: dict[str, int] | None = None) -> tuple[pd.DataFrame, dict]:
    """Rules 16a and 8: choose the line, set day 0, one event per (ticker, day 0), overlap rule. Reads no return."""
    notes: dict[str, int] = {}

    def bump(k: str, n: int = 1) -> None:
        notes[k] = notes.get(k, 0) + n

    rows = []
    for r in s.itertuples(index=False):
        d = r.date + dt.timedelta(days=(shift_days or {}).get(r.forum, 0))
        line, cik, tier = r.ticker, r.cik, r.tier
        ok = False
        for cand, ccik, ctier in ((r.ticker, r.cik, r.tier), (r.fallback_ticker, r.fallback_cik, "fallback")):
            if not cand or cand not in px.columns:
                continue
            col = px[cand].dropna()
            pos = int(col.index.searchsorted(pd.Timestamp(d)))
            if pos < len(col) and pos >= HISTORY and (col.index[pos] - pd.Timestamp(d)).days <= 5:
                line, cik, tier, ok = cand, ccik, (r.tier if ctier != "fallback" else f"{r.tier}>fallback"), True
                break
        if not ok:
            bump("no line with a close on day 0 and 260 prior trading days (rule 16a)")
            continue
        if line != r.ticker:
            bump("delisted line replaced by parent link (rule 16a)")
        idx = px.index
        pos = int(idx.searchsorted(pd.Timestamp(d)))
        rows.append(dict(forum=r.forum, ruling=r.ruling, inv=r.inv, decision_date=r.date, side=r.side, name=r.name,
                         tier=tier, ticker=line, cik=cik, link_dated=bool(r.link_dated), pos=pos,
                         day0=idx[pos].date() if pos < len(idx) else None))
    ev = pd.DataFrame(rows)
    if ev.empty:
        return ev, notes
    ev = ev[ev["day0"].notna()]
    out = []
    for t, g in ev.groupby("ticker"):
        last = None
        for pos, gg in g.sort_values("pos").groupby("pos", sort=True):
            if gg["side"].nunique() > 1 and gg["ruling"].nunique() == 1:
                bump("same line on both sides of one decision")
                continue
            if last is not None and pos - last <= OVERLAP:
                bump("overlapping event (rule 8)")
                continue
            last = pos
            keep = gg.assign(rank=gg["tier"].str.split(">").str[0].map(TIER_RANK)).sort_values("rank").iloc[0]
            row = keep.drop(labels="rank").to_dict()
            row["n_rulings"] = int(gg["ruling"].nunique())
            row["inv_all"] = ";".join(sorted({x for x in gg["inv"] if x}))
            if len(gg) > 1:
                bump("rows merged into one event per (ticker, day 0)", len(gg) - 1)
            out.append(row)
    return pd.DataFrame(out), notes


# ----------------------------------------------------------------------------- earnings and screen

_edates: dict[str, set] = {}


def edates_for(cik: str) -> set | None:
    if not cik:
        return None
    if cik not in _edates:
        if SELFTEST:
            rng = np.random.default_rng(int(cik))
            _edates[cik] = {dt.date(2005, 1, 20) + dt.timedelta(days=int(x)) for x in np.arange(0, 7800, 91) + rng.integers(0, 5)}
        else:
            try:
                _edates[cik] = earnings_dates(cik)
            except Exception as exc:  # noqa: BLE001
                log(f"earnings dates failed for {cik}: {str(exc)[:80]}")
                _edates[cik] = set()
    return _edates[cik]


def reaction(ar: pd.DataFrame, spy: pd.Series, pos: int, cik: str) -> dict | None:
    """Rule 9 screen at a position. Returns None if the window is incomplete."""
    idx = ar.index
    if pos < 1 or pos + 2 + HOLD >= len(idx):
        return None
    a, sg = ar["ar"].values, ar["sigma"].values
    if not np.isfinite(sg[pos]) or sg[pos] <= 0:
        return None
    R = a[pos] + a[pos + 1]
    z = R / (sg[pos] * math.sqrt(2))
    s0, s1 = float(spy.get(idx[pos], np.nan)), float(spy.get(idx[pos + 1], np.nan))
    calm = np.isfinite(s0) and np.isfinite(s1) and abs(s0) <= CALM and abs(s1) <= CALM
    ed = edates_for(cik)
    earn = None if ed is None else (near_earnings(idx[pos].date(), ed) or near_earnings(idx[pos + 1].date(), ed))
    return dict(R=R, z=z, sigma=float(sg[pos]), calm=calm, earn=earn,
                reacting=bool(abs(z) >= REACT_Z and calm and not earn))


# ----------------------------------------------------------------------------- stage 1: D and n*

def ar_panel(px: pd.DataFrame) -> tuple[dict, pd.Series]:
    ars = rolling_ar(px[[c for c in px.columns if c != "SPY"]], px["SPY"])
    return ars, np.log(px["SPY"]).diff()


def stage_nstar() -> None:
    require_frozen()
    s, _ = resolve_tiers(load_sides())
    px, _ = price_panel(sorted({t for t in s["ticker"] if t} | {t for t in s["fallback_ticker"] if t}))
    ev, notes = place_events(s, px)
    ars, spy = ar_panel(px)
    vals, seen = [], set()
    for t, g in ev.groupby("ticker"):
        if t not in ars:
            continue
        ar = ars[t]
        idx = ar.index
        cik = str(g["cik"].iloc[0])
        rpos = [int(idx.searchsorted(pd.Timestamp(d))) for d in g["decision_date"]]
        for p0 in rpos:
            for q in range(max(1, p0 - CTRL_SPAN), min(len(idx) - HOLD - 3, p0 + CTRL_SPAN)):
                if (t, q) in seen or any(abs(q - rp) <= CTRL_GAP for rp in rpos):
                    continue
                seen.add((t, q))
                x = reaction(ar, spy, q, cik)
                if x is None or not x["reacting"]:
                    continue
                a = ar["ar"].values
                vals.append(float(np.sign(x["R"]) * a[q + 2: q + 2 + HOLD].sum()) / (x["sigma"] * math.sqrt(HOLD)))
    v = np.asarray(vals)
    D = float(np.std(v, ddof=1)) if len(v) > 1 else float("nan")
    nstar = int(math.ceil(((Z_A + Z_B) * D / DELTA) ** 2)) if np.isfinite(D) else None
    rec = dict(spec_sha256=spec_sha(), computed_utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               delta=DELTA, control_days=int(len(v)), D=D, nstar=nstar, events_placed=int(len(ev)), notes=notes)
    NSTAR.parent.mkdir(parents=True, exist_ok=True)
    NSTAR.write_text(json.dumps(rec, indent=2))
    log(f"n* record: D {D:.4f} on {len(v)} control days, n* {nstar} -> {NSTAR}")


# ----------------------------------------------------------------------------- stage 2: returns

def event_returns(ev: pd.DataFrame, px: pd.DataFrame, hl: dict, ars: dict, spy: pd.Series) -> pd.DataFrame:
    beta = lagged_beta(px)
    for t, f in hl.items():
        cost_gate._cache[t] = f          # the cost gate reads EODHD high and low, not yfinance
    rows = []
    for r in ev.to_dict("records"):
        t = r["ticker"]
        if t not in ars:
            r["status"] = "no abnormal-return history"
            rows.append(r)
            continue
        ar = ars[t]
        pos = int(ar.index.searchsorted(pd.Timestamp(r["day0"])))
        if pos >= len(ar.index) or ar.index[pos].date() != r["day0"]:
            r["status"] = "day 0 outside the abnormal-return history"
            rows.append(r)
            continue
        x = reaction(ar, spy, pos, str(r["cik"]))
        if x is None:
            r["status"] = "window incomplete"
            rows.append(r)
            continue
        r.update(status="ok", z=x["z"], sigma=x["sigma"], calm=x["calm"],
                 earnings_unknown=x["earn"] is None, reacting=x["reacting"])
        if x["reacting"]:
            a = ar["ar"].values
            G = float(np.sign(x["R"]) * a[pos + 2: pos + 2 + HOLD].sum())
            b = float(beta[t].iloc[beta.index.searchsorted(pd.Timestamp(r["day0"]))]) if t in beta else float("nan")
            c = cost_gate.round_trip([(t, 1.0), ("SPY", b)], r["day0"]) if np.isfinite(b) else float("nan")
            scale = x["sigma"] * math.sqrt(HOLD)
            N = G - c if np.isfinite(c) else float("nan")
            r.update(direction="long" if x["R"] > 0 else "short", G=G, beta=b, cost=c, N=N, SG=G / scale, SN=N / scale,
                     entry=ar.index[pos + 1].date(), exit=ar.index[pos + 1 + HOLD].date())
        rows.append(r)
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------- inference (rules 14 to 18)

def clusters(df: pd.DataFrame, by: str = "date") -> np.ndarray:
    """Union-find: events sharing a day 0 or (for ITC) an investigation are one cluster; `by="ticker"` for the
    parent-firm variant."""
    n = len(df)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    keys: dict[str, int] = {}
    for i, r in enumerate(df.itertuples(index=False)):
        ks = [f"t:{r.ticker}"] if by == "ticker" else [f"d:{r.day0}"] + [f"i:{x}" for x in str(r.inv_all).split(";") if x]
        for k in ks:
            if k in keys:
                union(i, keys[k])
            else:
                keys[k] = i
    roots = [find(i) for i in range(n)]
    _, lab = np.unique(roots, return_inverse=True)
    return lab


def cluster_bootstrap_p(v: np.ndarray, lab: np.ndarray, draws: int = DRAWS, seed: int = SEED) -> float:
    ok = np.isfinite(v)
    v, lab = v[ok], lab[ok]
    if len(v) == 0:
        return float("nan")
    _, lab = np.unique(lab, return_inverse=True)
    k = lab.max() + 1
    sums = np.bincount(lab, weights=v, minlength=k)
    cnts = np.bincount(lab, minlength=k).astype(float)
    rng = np.random.default_rng(seed)
    means = np.empty(draws)
    for b0 in range(0, draws, 500):
        idx = rng.integers(0, k, size=(min(500, draws - b0), k))
        means[b0:b0 + len(idx)] = sums[idx].sum(axis=1) / cnts[idx].sum(axis=1)
    return float(np.mean(means <= 0))


def kolari_pynnonen(v: np.ndarray, rbar: float) -> tuple[float, float]:
    v = v[np.isfinite(v)]
    n = len(v)
    if n < 3 or not np.isfinite(rbar):
        return float("nan"), float("nan")
    t = v.mean() / (v.std(ddof=1) / math.sqrt(n))
    t_adj = t * math.sqrt(max(1 - rbar, 0) / (1 + (n - 1) * rbar)) if 1 + (n - 1) * rbar > 0 else float("nan")
    return t_adj, 0.5 * math.erfc(t_adj / math.sqrt(2))


def mean_cross_corr(ars: dict, tickers: list[str]) -> float:
    cols = {t: ars[t]["ar"] for t in tickers if t in ars}
    if len(cols) < 2:
        return float("nan")
    c = pd.DataFrame(cols).corr(min_periods=250).values
    off = c[~np.eye(len(c), dtype=bool)]
    off = off[np.isfinite(off)]
    return float(off.mean()) if len(off) else float("nan")


def stats(df: pd.DataFrame, by: str = "date", col: str = "SN") -> dict:
    ok = df[np.isfinite(df[col].astype(float))] if col in df else df.iloc[0:0]
    n = len(ok)
    if n == 0:
        return dict(n=0)
    v = ok[col].values.astype(float)
    k = max(1, math.ceil(0.05 * n))
    lab = clusters(ok, by)
    return dict(n=n, clusters=int(lab.max() + 1), mean=float(v.mean()), median=float(np.median(v)),
                trimmed=float(np.sort(v)[:-k].mean()) if n > k else float("nan"), k_trim=k,
                p=cluster_bootstrap_p(v, lab), hit=float((v > 0).mean()))


def verdict(sn: dict, sg: dict, nstar: int) -> str:
    """Rules 17 and 18, at the Holm level for Moon-T run before Tide (rule 15)."""
    if sn.get("n", 0) < nstar:
        return "UNSCORABLE"
    if sn["mean"] > 0 and sn["p"] < ALPHA_FIRST and sn["median"] > 0 and sn["trimmed"] > 0:
        return "SUPPORT"
    if sg.get("n") and sg["mean"] > 0 and sg["p"] < ALPHA_FIRST and sg["median"] > 0 and sg["trimmed"] > 0:
        return "SUPPORT (GROSS ONLY)"
    if sn["mean"] <= 0 or sn["trimmed"] <= 0:
        return "KILL"
    return "INCONCLUSIVE"


# ----------------------------------------------------------------------------- Databento quoted-spread variant

def _db_symbol(t: str) -> str:
    return t.replace("-", ".")


def _close_window(d: dt.date) -> tuple[str, str]:
    a = dt.datetime.combine(d, dt.time(15, 30), NY).astimezone(dt.timezone.utc)
    b = dt.datetime.combine(d, dt.time(16, 0), NY).astimezone(dt.timezone.utc)
    return a.strftime("%Y-%m-%dT%H:%M"), b.strftime("%Y-%m-%dT%H:%M")


def quoted_spreads(reqs: list[tuple[str, dt.date]]) -> tuple[dict, str]:
    """Median (ask - bid) / mid over 15:30 to 16:00 New York time, per (ticker, day), from XNAS.ITCH bbo-1m."""
    if SELFTEST:
        rng = np.random.default_rng(3)
        return {k: float(rng.uniform(0.0005, 0.004)) for k in reqs}, "synthetic quotes"
    key = os.environ.get("DATABENTO_API_KEY", "")
    if not key:
        return {}, "not run: DATABENTO_API_KEY is not set"
    import databento as db  # noqa: PLC0415
    client = db.Historical(key)
    cache = json.loads(QUOTE_CACHE.read_text()) if QUOTE_CACHE.exists() else {}
    todo = [k for k in reqs if f"{k[0]}|{k[1]}" not in cache]
    est = 0.0
    for t, d in todo:
        a, b = _close_window(d)
        try:
            est += float(client.metadata.get_cost(dataset="XNAS.ITCH", schema="bbo-1m", symbols=[_db_symbol(t)], start=a, end=b))
        except Exception as exc:  # noqa: BLE001
            log(f"Databento cost estimate failed for {t} {d}: {str(exc)[:80]}")
    if est > DATABENTO_CAP:
        return {}, f"not run: estimated Databento cost US${est:.2f} is above the cap of US${DATABENTO_CAP:.2f}"
    for t, d in todo:
        a, b = _close_window(d)
        val = float("nan")
        try:
            q = client.timeseries.get_range(dataset="XNAS.ITCH", schema="bbo-1m", symbols=[_db_symbol(t)], start=a, end=b).to_df()
            if len(q):
                bid, ask = q["bid_px_00"].astype(float), q["ask_px_00"].astype(float)
                ok = (bid > 0) & (ask >= bid)
                if ok.any():
                    val = float((((ask - bid) / ((ask + bid) / 2))[ok]).median())
        except Exception as exc:  # noqa: BLE001
            log(f"Databento quotes failed for {t} {d}: {str(exc)[:80]}")
        cache[f"{t}|{d}"] = val
    QUOTE_CACHE.parent.mkdir(parents=True, exist_ok=True)
    QUOTE_CACHE.write_text(json.dumps(cache))
    out = {k: cache.get(f"{k[0]}|{k[1]}", float("nan")) for k in reqs}
    return out, f"run; estimated cost of new requests US${est:.2f} (cap US${DATABENTO_CAP:.2f})"


def quoted_variant(conf: pd.DataFrame) -> tuple[pd.DataFrame, str]:
    e = conf[(conf["entry"] >= DATABENTO_FROM) & np.isfinite(conf["SN"].astype(float))].copy()
    if e.empty:
        return e, "no events with entry on or after 1 May 2018"
    reqs = sorted({(t, d) for t, d in zip(e["ticker"], e["entry"])} | {(t, d) for t, d in zip(e["ticker"], e["exit"])}
                  | {("SPY", d) for d in e["entry"]} | {("SPY", d) for d in e["exit"]})
    q, note = quoted_spreads(reqs)
    if not q:
        return e.iloc[0:0], note
    qc = []
    for r in e.itertuples(index=False):
        s = [q.get((r.ticker, r.entry)), q.get((r.ticker, r.exit)), q.get(("SPY", r.entry)), q.get(("SPY", r.exit))]
        qc.append(s[0] + s[1] + abs(r.beta) * (s[2] + s[3]) if all(x is not None and np.isfinite(x) for x in s) else float("nan"))
    e["cost_quoted"] = qc
    e["SNq"] = (e["G"] - e["cost_quoted"]) / (e["sigma"] * math.sqrt(HOLD))
    return e[np.isfinite(e["SNq"])], note


# ----------------------------------------------------------------------------- report

def srow(label: str, s: dict) -> str:
    if not s.get("n"):
        return f"| {label} | 0 | | | | |\n"
    return (f"| {label} | {s['n']} ({s['clusters']}) | {fmt(s['mean'])} | {fmt(s['median'])} | "
            f"{fmt(s['trimmed'])} | {s['p']:.3f} |\n")


HEAD = "| Sample | Events (clusters) | Mean | Median | Mean without largest 5% | Bootstrap p |\n|---|---|---|---|---|---|\n"


def stage_run() -> tuple[str, pd.DataFrame]:
    require_frozen()
    if not NSTAR.exists():
        sys.exit("data/moon_t/nstar.json is missing: run the nstar stage first")
    rec = json.loads(NSTAR.read_text())
    if rec["spec_sha256"] != spec_sha():
        sys.exit("n* was recorded against a different specification hash")
    nstar = int(rec["nstar"])
    raw = load_sides()
    s, tnotes = resolve_tiers(raw)
    px, hl = price_panel(sorted({t for t in s["ticker"] if t} | {t for t in s["fallback_ticker"] if t}))
    ev, notes = place_events(s, px)
    ars, spy = ar_panel(px)
    cal = calibration_set()
    ev["calibration"] = [(t, d) in cal for t, d in zip(ev["ticker"], ev["day0"])]
    ev["sample"] = np.where(ev["day0"] >= HOLDOUT_START, "holdout", "primary")
    ev = event_returns(ev, px, hl, ars, spy)
    react = ev[(ev.get("reacting", False) == True)].copy()  # noqa: E712
    conf = react[~react["calibration"] & react["link_dated"]]
    prim, hold = conf[conf["sample"] == "primary"], conf[conf["sample"] == "holdout"]
    sn, sg = stats(prim), stats(prim, col="SG")
    v = verdict(sn, sg, nstar)
    rbar = mean_cross_corr(ars, sorted(set(prim["ticker"])))
    kp_t, kp_p = kolari_pynnonen(prim["SN"].values.astype(float), rbar)

    L = ["# Result: Project Moon-T (the parent channel, tested as a trade net of costs)\n\n",
         f"Run {dt.date.today().isoformat()} against {'prereg/moon_t_prereg.md' if SPEC.exists() else 'the DRAFT (self-test)'}, "
         f"SHA-256 {spec_sha()}. n* recorded {rec['computed_utc']} before any event return: D = {rec['D']:.4f} on "
         f"{rec['control_days']} control days, delta {rec['delta']}, n* = {nstar}.\n\n",
         "## Counts\n\n",
         f"- Input rows {len(raw)}; named parties after rule 5: {len(s)}; events placed: {len(ev)}; "
         f"with a usable window: {int((ev['status'] == 'ok').sum())}; reacting: {len(react)}.\n",
         "- Exclusions and merges: " + "; ".join(f"{k} ({n})" for k, n in {**tnotes, **notes}.items()) + ".\n",
         "- Window status: " + "; ".join(f"{k} ({n})" for k, n in ev["status"].value_counts().items()) + ".\n",
         f"- Reacting events that are calibration events (rule 6): {int(react['calibration'].sum())}; GLEIF links without "
         f"start dates: {int((~react['link_dated']).sum())}; earnings dates unknown (no CIK): {int(react.get('earnings_unknown', pd.Series(dtype=bool)).fillna(False).sum())}.\n",
         f"- Confirmatory reacting events: primary {len(prim)} (with costs {sn.get('n', 0)}), holdout {len(hold)}.\n\n",
         "## Decision (rules 14 to 18)\n\n", HEAD, srow("Primary, SN (decides)", sn), srow("Primary, SG (gross)", sg),
         srow("Holdout, SN", stats(hold)),
         f"\nHolm (rule 15): Moon-T is run before Tide, so it is tested at {ALPHA_FIRST}; Holm-adjusted p = "
         f"{min(1.0, 2 * sn['p']) if sn.get('n') else float('nan'):.3f}. Kolari and Pynnonen adjusted t {fmt(kp_t)} "
         f"(one-sided p {kp_p:.3f}; mean cross-correlation of residuals {fmt(rbar)}), reported, not deciding.\n\n",
         f"Registered outcome: **{v}**\n\n"]
    if v == "SUPPORT":
        hs = stats(hold)
        ok = hs.get("n") and hs["mean"] > 0
        L.append(f"Holdout check (rule 19): {'mean SN above zero; carried forward to the paper log' if ok else 'Support not confirmed in the holdout; no paper trading'}.\n\n")

    # variants (rule 20), primary confirmatory sample unless stated
    L += ["## Variants (rule 20; reported, never deciding)\n\n", HEAD]
    for key, g in prim.groupby("forum"):
        L.append(srow(f"Forum: {key}", stats(g)))
    for key, g in prim.groupby(prim["tier"].str.split(">").str[0]):
        L.append(srow(f"Tier: {key}", stats(g)))
    L.append(srow("Directly listed parties", stats(prim[prim["tier"] == "direct"])))
    L.append(srow("Parent-resolved parties", stats(prim[prim["tier"] != "direct"])))
    L.append(srow("Long only", stats(prim[prim["direction"] == "long"])))
    L.append(srow("Raw (unscaled) N", stats(prim, col="N")))
    L.append(srow("Calibration events alone", stats(react[react["calibration"]])))
    L.append(srow("GLEIF links without start dates", stats(react[~react["link_dated"] & ~react["calibration"]])))
    L.append(srow("Bootstrap clustered by parent firm", stats(prim, by="ticker")))
    capped = prim.sort_values("day0").groupby("ticker").head(5)
    L.append(srow("At most five events per parent", stats(capped)))
    # ITC Presidential-review end: day 0 moved 60 calendar days after the final determination
    itc = s[s["forum"] == "itc_fd"]
    if len(itc):
        ev2, _ = place_events(itc, px, shift_days={"itc_fd": ITC_REVIEW_DAYS})
        if len(ev2):
            ev2["calibration"] = [(t, d) in cal for t, d in zip(ev2["ticker"], ev2["day0"])]
            ev2 = event_returns(ev2, px, hl, ars, spy)
            r2 = ev2[(ev2.get("reacting", False) == True) & ~ev2["calibration"] & ev2["link_dated"]]  # noqa: E712
            L.append(srow("ITC final determinations at the end of Presidential review", stats(r2[r2["day0"] < HOLDOUT_START])))
    qv, qnote = quoted_variant(prim)
    L.append(f"\nQuoted-spread cost (Databento, entries from 1 May 2018): {qnote}.\n\n")
    if len(qv):
        L += [HEAD, srow("Same events, Corwin and Schultz cost", stats(qv)), srow("Same events, quoted cost", stats(qv, col="SNq")),
              f"\nMedian round-trip cost: Corwin and Schultz {pct(float(qv['cost'].median()))}; quoted {pct(float(qv['cost_quoted'].median()))}.\n\n"]
    L.append("## Limitations\n\nAs the specification's pre-mortem: survivorship in EODHD's delisted coverage; GLEIF relationship "
             "periods; entry at the close of day +1; no borrow cost; common industry shocks across dates not modelled; Tier C "
             "ownership recall; acquirer completion dates; thin ADR and OTC lines; parent concentration.\n")
    out = result_path("moon_t")
    out.write_text("".join(L))
    ev.to_csv(out.with_suffix(".events.csv"), index=False)
    log(f"wrote {out}")
    return v, ev


# ----------------------------------------------------------------------------- self-test

def synthetic(drift: float, seed: int = 11) -> None:
    """Synthetic sides and prices. Reacting events get a planted two-day jump and a continuation of `drift`
    (in units of sigma x sqrt 5) over days +2 to +6."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2004-01-01", "2026-10-30")
    tick = [f"SYN{i:03d}" for i in range(220)]
    rows = []
    forums = ["scotus", "cafc", "itc_id", "itc_fd"]
    for i in range(2600):
        f = forums[i % 4]
        d = idx[int(rng.integers(400, len(idx) - 30))].date() - dt.timedelta(days=int(rng.integers(0, 2)))
        inv = f"337-{int(rng.integers(1000, 1300))}" if f.startswith("itc") else ""
        t = tick[int(rng.integers(0, len(tick)))]
        tier = str(rng.choice(["direct", "A", "B1", "B2", "C"], p=[0.4, 0.1, 0.25, 0.15, 0.1]))
        rows.append(dict(forum=f, ruling=f"{f}{i}", inv=inv, date=d.isoformat(), side=str(rng.choice(["p", "r"])),
                         name=f"N{i}", tier=tier, ticker=t, cik=str(100000 + tick.index(t)),
                         fallback_ticker="", fallback_cik="", link_dated=str(bool(rng.random() > 0.05))))
        if rng.random() < 0.03:   # a second, lower tier naming another line: rule 5
            rows.append({**rows[-1], "tier": "C", "ticker": tick[int(rng.integers(0, len(tick)))]})
    s = pd.DataFrame(rows)
    DATA.mkdir(parents=True, exist_ok=True)
    s.to_csv(SIDES, index=False)
    spy_r = rng.normal(0.0003, 0.010, len(idx))
    SYN.clear()
    SYN["SPY"] = pd.DataFrame({"close": 100 * np.exp(np.cumsum(spy_r))}, index=idx)
    SYN["SPY"]["high"], SYN["SPY"]["low"] = SYN["SPY"]["close"] * 1.004, SYN["SPY"]["close"] * 0.996
    for t in tick:
        sig = float(rng.uniform(0.010, 0.025))
        e = rng.normal(0, sig, len(idx))
        for d in s.loc[s["ticker"] == t, "date"]:
            p = int(idx.searchsorted(pd.Timestamp(d)))
            if p + 8 < len(idx) and rng.random() < 0.3:
                sgn = 1 if rng.random() < 0.5 else -1
                e[p] += sgn * 3.5 * sig
                e[p + 1] += sgn * 1.0 * sig
                e[p + 2: p + 7] += sgn * drift * sig * math.sqrt(HOLD) / HOLD
        c = 100 * np.exp(np.cumsum(float(rng.uniform(0.6, 1.4)) * spy_r + e))
        w = np.abs(rng.normal(0.008, 0.003, len(idx)))
        SYN[t] = pd.DataFrame({"close": c, "high": c * (1 + w), "low": c * (1 - w)}, index=idx)
    for f in (NSTAR, QUOTE_CACHE):
        if f.exists():
            f.unlink()


def selftest() -> None:
    os.environ.setdefault("RULINGS_SCRATCH", str(SCRATCH / "results"))
    # unit checks
    df = pd.DataFrame(dict(ticker=["A", "B", "C", "D"], day0=[dt.date(2020, 1, 2)] * 2 + [dt.date(2020, 1, 3), dt.date(2020, 1, 6)],
                           inv_all=["", "", "337-1", "337-1"]))
    lab = clusters(df)
    assert lab[0] == lab[1] and lab[2] == lab[3] and lab[0] != lab[2], "clusters: shared date or investigation"
    assert cluster_bootstrap_p(np.array([1.0, 1.0, 1.0]), np.array([0, 0, 0])) == 0.0
    t = pd.DataFrame(dict(forum=["x", "x"], ruling=["1", "1"], side=["p", "p"], name=["n", "n"], tier=["C", "B1"], ticker=["Q", "R"]))
    r, n = resolve_tiers(t)
    assert len(r) == 1 and r["ticker"].iloc[0] == "R" and list(n.values()) == [1], "rule 5: highest tier wins"
    assert math.ceil(((Z_A + Z_B) * 1.0 / DELTA) ** 2) == 99, "rule 16 formula"
    results = {}
    for drift in (0.0, 1.0):
        synthetic(drift)
        stage_nstar()
        rec = json.loads(NSTAR.read_text())
        assert rec["nstar"] and rec["control_days"] > 100, "n* recorded on control days"
        v, ev = stage_run()
        prim = ev[(ev.get("reacting") == True) & (ev["sample"] == "primary") & ev["link_dated"]]  # noqa: E712
        results[drift] = (v, float(np.nanmean(prim["SG"].astype(float))), float(np.nanmean(prim["SN"].astype(float))))
        log(f"self-test drift {drift}: verdict {v}; mean SG {results[drift][1]:+.3f}, mean SN {results[drift][2]:+.3f} "
            f"on {len(prim)} events; n* {rec['nstar']}")
    assert abs(results[0.0][1]) < 0.15, "no planted drift: mean gross SG near zero"
    assert results[0.0][2] < results[0.0][1], "costs lower the net return"
    assert results[1.0][1] > 0.7, "planted drift recovered in gross SG"
    assert results[0.0][0] in ("KILL", "INCONCLUSIVE", "UNSCORABLE"), "null does not support"
    log("self-test passed; nothing written under data/ or results/")


def main() -> None:
    if SELFTEST:
        selftest()
        return
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    if stage == "nstar":
        stage_nstar()
    elif stage == "run":
        stage_run()
    else:
        sys.exit("usage: python scripts/moon_t.py nstar|run   (RULINGS_SELFTEST=1 for the self-test)")


if __name__ == "__main__":
    main()
