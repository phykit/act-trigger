"""Moon-T single price run (draft; to be frozen with the specification). Implements draft rules 9 to 18.

Order of operations (rule 16: n* is fixed before any event return is read):
  1. load daily closes and Corwin-Schultz inputs for every event line and its benchmark (rule 8a);
  2. control days per line (Tide item 6: the line's other days within 252 sessions of day 0 with |z| >= 2 and no event)
     -> reference dispersion D (sd of sign-adjusted scaled five-day residual return, gross) -> n*; written to disk;
  3. only then: event reactions, screens, G, N, SN, inference, verdict.

Pure functions take pandas objects so that the whole pipeline can be tested on synthetic prices (--selftest)
without fetching any real event price. The EODHD loader is used only by the real run.
"""
from __future__ import annotations

import json, math, os, sys
from pathlib import Path

import numpy as np
import pandas as pd

EST, SIG, Z_MIN, MKT_MAX = 250, 60, 2.0, 0.02
DELTA = float(os.environ.get("MOONT_DELTA", 0.25))
SEED, DRAWS = 20261128, 10_000
ALPHA_FIRST = 0.025          # rule 15: Holm, Moon-T run before Tide's PTAB arm


# ------------------------------------------------------------------ building blocks

def market_model(r: pd.Series, m: pd.Series, t: int):
    """OLS on the EST sessions ending at t-1 (index positions); returns alpha, beta, residual sigma over SIG sessions."""
    a, b = max(0, t - EST), t
    y, x = r.iloc[a:b].values, m.iloc[a:b].values
    if len(y) < 120 or np.isnan(y).any() or np.isnan(x).any():
        return None
    beta = np.cov(x, y, ddof=1)[0, 1] / np.var(x, ddof=1)
    alpha = y.mean() - beta * x.mean()
    res = (r.iloc[t - SIG:t] - alpha - beta * m.iloc[t - SIG:t]).values
    return alpha, beta, float(np.std(res, ddof=1))


def ar(r, m, alpha, beta, i):
    return float(r.iloc[i] - alpha - beta * m.iloc[i])


def reaction(r, m, t):
    """Two-day reaction at position t (day 0). Returns dict or None."""
    mm = market_model(r, m, t)
    if mm is None or t + 6 >= len(r):
        return None
    alpha, beta, sigma = mm
    R = ar(r, m, alpha, beta, t) + ar(r, m, alpha, beta, t + 1)
    z = R / (sigma * math.sqrt(2))
    mkt_ok = abs(m.iloc[t]) <= MKT_MAX and abs(m.iloc[t + 1]) <= MKT_MAX
    car = sum(ar(r, m, alpha, beta, t + k) for k in range(2, 7))
    G = math.copysign(1, R) * car
    return dict(alpha=alpha, beta=beta, sigma=sigma, R=R, z=z, mkt_ok=mkt_ok, G=G)


def cs_spread(h: pd.Series, l: pd.Series, i: int) -> float:
    """Corwin and Schultz (2012) two-day high-low spread estimate at position i, floored at zero."""
    try:
        b = math.log(h.iloc[i] / l.iloc[i]) ** 2 + math.log(h.iloc[i + 1] / l.iloc[i + 1]) ** 2
        g = math.log(max(h.iloc[i], h.iloc[i + 1]) / min(l.iloc[i], l.iloc[i + 1])) ** 2
        k = 3 - 2 * math.sqrt(2)
        a = (math.sqrt(2 * b) - math.sqrt(b)) / k - math.sqrt(g / k)
        return max(0.0, 2 * (math.exp(a) - 1) / (1 + math.exp(a)))
    except (ValueError, ZeroDivisionError, IndexError):
        return float("nan")


def control_values(r, m, t, event_pos: set):
    """Sign-adjusted scaled five-day residual returns on the line's control days around day 0."""
    out = []
    for c in range(max(EST, t - 252), min(len(r) - 7, t + 252)):
        if abs(c - t) < 7 or c in event_pos:
            continue
        x = reaction(r, m, c)
        if x and abs(x["z"]) >= Z_MIN and x["mkt_ok"]:
            out.append(x["G"] / (x["sigma"] * math.sqrt(5)))
    return out


def cluster_bootstrap(values: np.ndarray, clusters: np.ndarray, draws=DRAWS, seed=SEED):
    rng = np.random.default_rng(seed)
    keys = np.unique(clusters)
    groups = [values[clusters == k] for k in keys]
    means = np.empty(draws)
    for d in range(draws):
        pick = rng.integers(0, len(groups), len(groups))
        means[d] = np.concatenate([groups[i] for i in pick]).mean()
    return float((means <= 0).mean())


def trimmed_mean(v: np.ndarray):
    k = max(2, int(math.ceil(0.05 * len(v))))
    return float(np.sort(v)[:-k].mean()) if len(v) > k else float("nan")


def verdict(sn, gross_sn, clusters, n_star):
    n = len(sn)
    if n < n_star:
        return "UNSCORABLE", dict(n=n, n_star=n_star)
    p = cluster_bootstrap(sn, clusters)
    ok = sn.mean() > 0 and p < ALPHA_FIRST and np.median(sn) > 0 and trimmed_mean(sn) > 0
    if ok:
        return "SUPPORT", dict(n=n, mean=sn.mean(), p=p)
    pg = cluster_bootstrap(gross_sn, clusters)
    if gross_sn.mean() > 0 and pg < ALPHA_FIRST and np.median(gross_sn) > 0 and trimmed_mean(gross_sn) > 0:
        return "SUPPORT (GROSS ONLY)", dict(n=n, mean=sn.mean(), p=p, gross_p=pg)
    if sn.mean() <= 0:            # Tide's Kill rule with n* in place of 100 events
        return "KILL", dict(n=n, mean=sn.mean(), p=p)
    return "INCONCLUSIVE", dict(n=n, mean=sn.mean(), p=p)


# ------------------------------------------------------------------ pipeline

def run(events: pd.DataFrame, prices: dict, bench_of: dict, out: Path):
    """events: line, day0, cluster. prices: line -> DataFrame(date index; close, high, low)."""
    out.mkdir(parents=True, exist_ok=True)
    rets = {k: v["close"].pct_change() for k, v in prices.items()}
    pos = {}
    for e in events.itertuples():
        idx = prices[e.line].index
        p = idx.searchsorted(pd.Timestamp(e.day0))
        pos.setdefault(e.line, set()).add(int(p))
    # Step 2: reference dispersion and n*, before any event return
    ctrl = []
    for e in events.itertuples():
        b = bench_of[e.line]
        t = int(prices[e.line].index.searchsorted(pd.Timestamp(e.day0)))
        ctrl += control_values(rets[e.line], rets[b].reindex(rets[e.line].index), t, pos[e.line])
    D = float(np.std(ctrl, ddof=1)) if len(ctrl) > 30 else float("nan")
    n_star = math.ceil(((1.645 + 0.842) * D / DELTA) ** 2) if D == D else 10 ** 9
    (out / "reference_dispersion.json").write_text(json.dumps(dict(D=D, n_control=len(ctrl), delta=DELTA, n_star=n_star)))
    # Step 3: events
    rows = []
    for e in events.itertuples():
        b = bench_of[e.line]
        r, m = rets[e.line], rets[b].reindex(rets[e.line].index)
        t = int(prices[e.line].index.searchsorted(pd.Timestamp(e.day0)))
        x = reaction(r, m, t)
        if not x or abs(x["z"]) < Z_MIN or not x["mkt_ok"]:
            continue
        ph, pb = prices[e.line], prices[b].reindex(prices[e.line].index)
        cost = 2 * cs_spread(ph["high"], ph["low"], t + 1) + abs(x["beta"]) * 2 * cs_spread(pb["high"], pb["low"], t + 1)
        if cost != cost:
            continue
        N = x["G"] - cost
        scale = x["sigma"] * math.sqrt(5)
        rows.append(dict(line=e.line, day0=e.day0, cluster=e.cluster, z=x["z"], G=x["G"], cost=cost, N=N,
                         SN=N / scale, SG=x["G"] / scale))
    ev = pd.DataFrame(rows)
    ev.to_csv(out / "reacting_events.csv", index=False)
    if ev.empty:
        res = ("UNSCORABLE", dict(n=0, n_star=n_star))
    else:
        res = verdict(ev.SN.values, ev.SG.values, ev.cluster.astype(str).values, n_star)
    (out / "verdict.json").write_text(json.dumps(dict(verdict=res[0], **{k: float(v) for k, v in res[1].items()})))
    return res, D, n_star, ev


# ------------------------------------------------------------------ self-test on synthetic prices only

def synthetic(drift: float, n_lines=60, n_days=1600, events_per_line=8, seed=1):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2015-01-01", periods=n_days)
    mret = rng.normal(0.0003, 0.008, n_days)
    prices = {"BENCH": pd.DataFrame({"close": 100 * np.cumprod(1 + mret)}, index=dates)}
    prices["BENCH"]["high"] = prices["BENCH"].close * 1.004
    prices["BENCH"]["low"] = prices["BENCH"].close * 0.996
    ev = []
    for i in range(n_lines):
        eps = rng.normal(0, 0.015, n_days)
        days = rng.choice(np.arange(400, n_days - 20), events_per_line, replace=False)
        for d in days:
            jump = rng.choice([-1, 1]) * 0.06
            eps[d] += jump
            eps[d + 2:d + 7] += np.sign(jump) * drift / 5      # continuation of size drift over five days
            ev.append(dict(line=f"L{i}", day0=str(dates[d].date()), cluster=str(dates[d].date())))
        r = 1.0 * mret + eps
        c = 50 * np.cumprod(1 + r)
        prices[f"L{i}"] = pd.DataFrame({"close": c, "high": c * 1.006, "low": c * 0.994}, index=dates)
    return pd.DataFrame(ev), prices, {f"L{i}": "BENCH" for i in range(n_lines)}


def selftest():
    import tempfile
    for drift, expect in ((0.0, {"KILL", "INCONCLUSIVE", "UNSCORABLE"}), (0.03, {"SUPPORT", "UNSCORABLE"})):
        ev, prices, bench = synthetic(drift)
        res, D, n_star, e = run(ev, prices, bench, Path(tempfile.mkdtemp()))
        print(f"drift {drift}: verdict {res[0]}, D {D:.3f}, n* {n_star}, reacting {len(e)}, "
              f"mean SN {e.SN.mean() if len(e) else float('nan'):.3f}")
        assert res[0] in expect, (drift, res)
    print("selftest passed")


if __name__ == "__main__":
    if os.environ.get("MOONT_SELFTEST"):
        selftest()
    else:
        sys.exit("The real run is not enabled until the specification is frozen and hashed.")
