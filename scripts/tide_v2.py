"""Project Tide v2: Tide v1 with a survivorship-corrected security master (draft docs/drafts/tide_v2_prereg_DRAFT.md).

Every rule is Tide v1's (prereg/tide_prereg.md) except the three changes the v2 draft makes:
  1. Security master and prices: parties are matched (Earth v1 normalisation, exact) against EDGAR's current company
     list plus EODHD's active and delisted US common-stock lists; prices, highs and lows come from EODHD. A company is
     kept only if its EODHD history covers 260 trading days before day 0 and ten after (Tide v1 item 6).
  2. Parties: a named party that is not itself listed is resolved to its listed parent by tier B1 (a 10-K Exhibit 21
     filed in the three years to day 0 names it) and then tier B2 (a GLEIF parent relationship in force on day 0).
     Tier A (court disclosure) has no PTAB source beyond the real parties in interest, which counting rule 3 already
     reads. Tier C is not used.
  3. Secondary statistics: SN (net return scaled by sigma x sqrt(5), Moon-T rule 12), a bootstrap clustered by
     decision date, and the Kolari and Pynnonen adjusted t. They do not decide Tide v2.

Input: data/tide/ptab_decisions.csv (trial, kind, date, side, name), as Tide v1.
Joint rule (v2 draft): a trading claim needs SUPPORT under v1 and v2; this script reports v2 only.

Usage: python scripts/tide_v2.py            (refuses until prereg/tide_v2_prereg.md exists)
       RULINGS_SELFTEST=1 RULINGS_SCRATCH=/tmp/t2 python scripts/tide_v2.py
"""
from __future__ import annotations

import datetime as dt
import hashlib
import math
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from appeals_common import (ROOT, SELFTEST, bootstrap_mean_p, edgar_tickers, ex21_parent_pit, log,  # noqa: E402
                            near_earnings, normalise, rolling_ar, sec_get)
import cost_gate  # noqa: E402
import moon_t as mt  # noqa: E402  (EODHD prices, SEC 8-K screen, cluster bootstrap, Kolari and Pynnonen)
from resolver import Gleif, gleif_entity, gleif_parent  # noqa: E402
import tide as t1  # noqa: E402  (Tide v1 constants, arm statistics and verdict, unchanged)

SPEC = ROOT / "prereg" / "tide_v2_prereg.md"
PTAB_FILE = ROOT / "data" / "tide" / "ptab_decisions.csv"
SCRATCH = Path(os.environ.get("RULINGS_SCRATCH", tempfile.gettempdir())) / "tide_v2_selftest"
OUT = SCRATCH if SELFTEST else ROOT / "results"
LISTS = [ROOT / "data" / "resolver" / f"eodhd_US_{k}.csv" for k in ("active", "delisted")]
GLEIF_CACHE = (SCRATCH if SELFTEST else ROOT / "data" / "tide") / "gleif_cache.json"
SEED = 20261030                      # Tide v1's bootstrap seed, used for every v2 bootstrap
SPY = "SPY.US"
RBAR: dict[str, float] = {}         # mean cross-correlation of event lines' abnormal returns, per arm (Kolari and Pynnonen)


# ----------------------------------------------------------------------------- change 1: security master

def security_master() -> tuple[dict[str, list[dict]], dict]:
    """Normalised name -> candidate listings [{code, cik, source}]. EDGAR first, so an EDGAR match is preferred
    (Tide v1 item 6: the first ticker in the EDGAR list)."""
    tick = edgar_tickers()
    m: dict[str, list[dict]] = {}
    for r in tick.itertuples(index=False):
        m.setdefault(r.norm, []).append(dict(code=str(r.ticker), cik=str(r.cik), source="edgar"))
    notes = {"EDGAR companies": len(tick)}
    edgar_codes = set(tick["ticker"].astype(str))
    for f in LISTS:
        if SELFTEST or not f.exists():
            continue
        e = pd.read_csv(f, dtype=str, keep_default_na=False)
        e = e[e["Type"].str.lower() == "common stock"]
        notes[f"EODHD {f.stem.split('_')[-1]} common stock"] = len(e)
        for code, name in zip(e["Code"], e["Name"]):
            if code in edgar_codes:
                continue
            m.setdefault(normalise(name), []).append(dict(code=code, cik="", source=f.stem.split("_")[-1]))
    if SELFTEST:
        for i in range(5):            # delisted companies absent from EDGAR's current list
            m.setdefault(normalise(f"Gone Corp {i}"), []).append(dict(code=f"GONE{i}", cik="", source="delisted"))
    return m, notes


def direct(name: str, master: dict) -> tuple[dict | None, str]:
    c = master.get(normalise(name), [])
    if not c:
        return None, "none"
    ed = [x for x in c if x["source"] == "edgar"]
    if ed:
        return ed[0], "edgar"
    if len({x["code"] for x in c}) == 1:
        return c[0], c[0]["source"]
    return None, "ambiguous"


# EDGAR's full company index (all filers, former ones included), to give delisted companies found only in EODHD's lists
# an SEC filer number so Tide v1's 8-K screen applies to them (operator decision, 4 December 2026).
CIK_INDEX = (SCRATCH if SELFTEST else ROOT / "data" / "tide") / "edgar_cik_lookup.csv.gz"
_cik_index: dict[str, set[str]] | None = None


def former_filer_cik(name: str) -> str:
    """The CIK whose EDGAR entity name normalises to the same key as `name`; "" if none or several."""
    global _cik_index
    if _cik_index is None:
        if SELFTEST:
            df = pd.DataFrame({"name": [f"GONE CORP {i}" for i in range(3)], "cik": [f"{900000 + i:010d}" for i in range(3)]})
        elif CIK_INDEX.exists():
            df = pd.read_csv(CIK_INDEX, dtype=str, keep_default_na=False)
        else:
            raw = sec_get("https://www.sec.gov/Archives/edgar/cik-lookup-data.txt", timeout=300).text
            recs = []
            for line in raw.splitlines():           # "NAME:CIK:" per line; names can contain colons
                parts = line.rstrip().rstrip(":").rsplit(":", 1)
                if len(parts) == 2 and parts[1].isdigit():
                    recs.append((parts[0], f"{int(parts[1]):010d}"))
            df = pd.DataFrame(recs, columns=["name", "cik"])
            CIK_INDEX.parent.mkdir(parents=True, exist_ok=True)
            df.to_csv(CIK_INDEX, index=False, compression="gzip")
        _cik_index = {}
        for n, c in zip(df["name"], df["cik"]):
            _cik_index.setdefault(normalise(n), set()).add(c)
    hits = _cik_index.get(normalise(name), set())
    return next(iter(hits)) if len(hits) == 1 else ""


# ----------------------------------------------------------------------------- change 2: parents (B1, B2)

def resolve_parties(dec: pd.DataFrame, master: dict) -> tuple[pd.DataFrame, dict]:
    notes: dict[str, int] = {}

    def bump(k: str) -> None:
        notes[k] = notes.get(k, 0) + 1

    tick = edgar_tickers()
    g = Gleif(GLEIF_CACHE)
    gcache: dict[str, dict | None] = {}
    rows = []
    for r in dec.itertuples(index=False):
        hit, how = direct(str(r.name), master)
        if hit:
            cik = hit["cik"]
            if not cik:
                cik = former_filer_cik(str(r.name))
                bump("EODHD-only company: filer number found in EDGAR's full index" if cik
                     else "EODHD-only company: no unique filer number in EDGAR's full index (unscreened, flagged)")
            rows.append(dict(r._asdict(), ticker=hit["code"], cik=cik, tier=f"direct ({how})"))
            bump(f"direct, {how}")
            continue
        if how == "ambiguous":
            bump("direct match ambiguous (several EODHD codes, none in EDGAR): excluded")
            continue
        ex = ex21_parent_pit(str(r.name), r.date, tick)
        if ex.get("status") == "resolved" and ex.get("ticker"):
            rows.append(dict(r._asdict(), ticker=str(ex["ticker"]), cik=str(ex["cik"]), tier="B1"))
            bump("B1, Exhibit 21")
            continue
        if r.name not in gcache:
            ent = gleif_entity(g, str(r.name))
            gcache[r.name] = gleif_parent(g, ent["lei"]) if ent and ent.get("status") == "found" else None
        par = gcache[r.name]
        ph, _ = direct(par["name"], master) if par and par.get("name") else (None, "none")
        if ph and par.get("start") and par["start"] <= r.date.isoformat():
            rows.append(dict(r._asdict(), ticker=ph["code"], cik=ph["cik"], tier="B2"))
            bump("B2, GLEIF in force on day 0")
        elif ph:
            bump("B2, GLEIF link without a start date or starting after day 0: excluded")
        else:
            bump("not resolved")
    g.save()
    cols = list(dec.columns) + ["ticker", "cik", "tier"]
    return pd.DataFrame(rows, columns=cols), notes


# ----------------------------------------------------------------------------- events (Tide v1 rules, EODHD prices)

def prices(tickers: list[str]) -> tuple[pd.DataFrame, dict]:
    hist = {x: mt.eod_history(f"{x}.US") for x in tickers}
    hist[SPY] = mt.eod_history(SPY)
    px = pd.DataFrame({x: h["close"] for x, h in hist.items() if len(h)}).sort_index()
    hl = {f"{x}.US" if x != SPY else SPY: h.rename(columns={"high": "High", "low": "Low"})[["High", "Low"]]
          for x, h in hist.items() if len(h)}
    for k, f in hl.items():
        cost_gate._cache[k] = f
    return px, hl


def arm(d: pd.DataFrame, kind: str, all_dec_dates: dict) -> tuple[pd.DataFrame, dict]:
    notes: dict[str, int] = {}

    def bump(k: str) -> None:
        notes[k] = notes.get(k, 0) + 1

    d = d[d["kind"] == kind]
    d = d[(d["date"] >= t1.PRIMARY[0]) & (d["date"] <= t1.HOLDOUT[1])]
    d = d.drop_duplicates(["trial", "side", "ticker"])
    both = d.groupby(["trial", "ticker"])["side"].nunique()
    both = set(both[both > 1].index)
    notes["ticker on both sides of a trial"] = len(both)
    d = d[[(a, b) not in both for a, b in zip(d["trial"], d["ticker"])]]
    if d.empty:
        return pd.DataFrame(), notes
    px, _ = prices(sorted(set(d["ticker"])))
    if SPY not in px:
        sys.exit("no EODHD history for SPY.US")
    ars = rolling_ar(px[[c for c in px.columns if c != SPY]], px[SPY])
    lret = np.log(px).diff()
    rm = lret[SPY]
    beta = {c: (lret[c].rolling(250, min_periods=200).cov(rm) / rm.rolling(250, min_periods=200).var()).shift(1)
            for c in px.columns if c != SPY}
    rows = []
    for t, g in d.groupby("ticker"):
        if t not in ars:
            notes["no EODHD price history"] = notes.get("no EODHD price history", 0) + g["date"].nunique()
            continue
        ar = ars[t]
        idx = ar.index
        cik = str(g["cik"].iloc[0] or "")
        g = g.assign(pos=[int(idx.searchsorted(pd.Timestamp(x))) for x in g["date"]])
        last = None
        for pos, gg in g.sort_values("pos").groupby("pos", sort=True):
            if gg["side"].nunique() > 1:
                bump("different sides on one day")
                continue
            if last is not None and pos - last <= t1.OVERLAP:
                bump("overlapping event")
                continue
            last = pos
            if pos + 10 >= len(idx) or int(px[t].loc[:idx[pos]].notna().sum()) <= 260:
                bump("window incomplete (listing does not cover 260 sessions before and 10 after)")
                continue
            a, sg = ar["ar"].values, ar["sigma"].values
            if not np.isfinite(sg[pos]) or sg[pos] <= 0:
                bump("no sigma on day 0")
                continue
            R = a[pos] + a[pos + 1]
            z = R / (sg[pos] * math.sqrt(2))
            d0, d1 = idx[pos].date(), idx[pos + 1].date()
            s0, s1 = float(rm.get(idx[pos], np.nan)), float(rm.get(idx[pos + 1], np.nan))
            calm = np.isfinite(s0) and np.isfinite(s1) and abs(s0) <= t1.CALM and abs(s1) <= t1.CALM
            earn, screened = False, bool(cik)
            if abs(z) >= t1.REACT_Z and cik:
                ed = mt.us_filer_earnings(cik)
                earn = near_earnings(d0, ed) or near_earnings(d1, ed)
            reacting = abs(z) >= t1.REACT_Z and calm and not earn
            row = dict(arm=f"ptab {kind}", ticker=t, cik=cik, tier=";".join(sorted(set(gg["tier"]))),
                       trials=";".join(sorted(set(gg["trial"]))), date=d0, side=gg["side"].iloc[0], z=z,
                       reacting=reacting, earnings_screened=screened,
                       sample="primary" if d0 <= t1.PRIMARY[1] else "holdout", year=d0.year)
            if reacting:
                G = float(np.sign(R) * a[pos + 2: pos + 2 + t1.HOLD].sum())
                b = float(beta[t].get(idx[pos], np.nan))
                c = cost_gate.round_trip([(f"{t}.US", 1.0), (SPY, b)], d0) if np.isfinite(b) else float("nan")
                N = G - c if np.isfinite(c) else float("nan")
                scale = float(sg[pos]) * math.sqrt(t1.HOLD)
                rpos = {int(idx.searchsorted(pd.Timestamp(x))) for x in all_dec_dates.get(t, set())}
                ctrl = []
                for q in range(max(1, pos - t1.CTRL_SPAN), min(len(idx) - t1.HOLD - 2, pos + t1.CTRL_SPAN)):
                    if any(abs(q - rp) <= t1.CTRL_GAP for rp in rpos) or not np.isfinite(sg[q]) or sg[q] <= 0:
                        continue
                    Rq = a[q] + a[q + 1]
                    if abs(Rq / (sg[q] * math.sqrt(2))) < t1.REACT_Z:
                        continue
                    q0, q1 = float(rm.get(idx[q], np.nan)), float(rm.get(idx[q + 1], np.nan))
                    if not (np.isfinite(q0) and np.isfinite(q1) and abs(q0) <= t1.CALM and abs(q1) <= t1.CALM):
                        continue
                    if cik and (near_earnings(idx[q].date(), mt.us_filer_earnings(cik))
                                or near_earnings(idx[q + 1].date(), mt.us_filer_earnings(cik))):
                        continue
                    ctrl.append(float(np.sign(Rq) * a[q + 2: q + 2 + t1.HOLD].sum()))
                row.update(G=G, beta=b, cost=c, N=N, SG=G / scale, SN=N / scale,
                           direction="long" if R > 0 else "short", n_control=len(ctrl),
                           control_mean=float(np.mean(ctrl)) if ctrl else float("nan"))
            rows.append(row)
    out = pd.DataFrame(rows)
    used = sorted(set(out.loc[out["reacting"], "ticker"])) if len(out) else []
    if len(used) >= 2:
        c = pd.DataFrame({t: ars[t]["ar"] for t in used}).corr(min_periods=250).values
        off = c[~np.eye(len(c), dtype=bool)]
        off = off[np.isfinite(off)]
        RBAR[kind] = float(off.mean()) if len(off) else float("nan")
    return out, notes


# ----------------------------------------------------------------------------- change 3: secondary statistics

def secondary(ev: pd.DataFrame, kind: str) -> dict:
    ok = ev[np.isfinite(ev["SN"].astype(float))] if len(ev) else ev
    if not len(ok):
        return dict(n=0)
    v = ok["SN"].values.astype(float)
    lab = pd.factorize(ok["date"])[0]                      # clustered by decision date
    rbar = RBAR.get(kind, float("nan"))
    kp_t, kp_p = mt.kolari_pynnonen(v, rbar)
    return dict(n=len(v), clusters=int(lab.max() + 1), meanSN=float(v.mean()), medianSN=float(np.median(v)),
                p_cluster=mt.cluster_bootstrap_p(v, lab, seed=SEED), kp_t=kp_t, kp_p=kp_p, rbar=rbar)


def spec_sha() -> str:
    p = SPEC if SPEC.exists() else ROOT / "docs" / "drafts" / "tide_v2_prereg_DRAFT.md"
    return hashlib.sha256(p.read_bytes()).hexdigest()


def report(dec: pd.DataFrame) -> Path:
    master, mnotes = security_master()
    dec = dec.copy()
    dec["date"] = pd.to_datetime(dec["date"]).dt.date
    res, rnotes = resolve_parties(dec, master)
    all_dates: dict[str, set] = {}
    for t, g in res.groupby("ticker"):
        all_dates[t] = set(g["date"])
    L = ["# Result: Project Tide v2 (Tide v1 with a survivorship-corrected security master)\n\n",
         f"Run {dt.date.today().isoformat()} against tide_v2_prereg.md, SHA-256 {spec_sha()}; Tide v1's rules otherwise. "
         "A trading claim needs SUPPORT under v1 and v2 (joint rule); this report is v2's.\n\n",
         "## Security master and parties\n\n", "".join(f"- {k}: {v}\n" for k, v in {**mnotes, **rnotes}.items()), "\n"]
    frames, pstats = [], {}
    for kind, title in (("fwd", "final written decisions (primary; decides Tide v2)"),
                        ("institution", "institution decisions (secondary)")):
        ev, notes = arm(res, kind, all_dates)
        frames.append(ev)
        L.append(f"## PTAB arm: {title}\n\n")
        if ev.empty:
            L.append("No matched events.\n\n")
            continue
        prim = ev[(ev["sample"] == "primary") & ev["reacting"]]
        hold = ev[(ev["sample"] == "holdout") & ev["reacting"]]
        sp, sh = t1.arm_stats(prim), t1.arm_stats(hold)
        pstats[kind] = sp
        L.append(f"- Events with usable windows, primary: {int((ev['sample'] == 'primary').sum())}; reacting: {len(prim)}; "
                 f"of which not screened for earnings (no SEC filer number): {int((~prim['earnings_screened']).sum())}.\n")
        L.append("- Excluded: " + "; ".join(f"{k} ({v})" for k, v in notes.items()) + "\n\n")
        L.append("| Primary sample | Value |\n|---|---|\n" + "".join(t1.stats_rows(sp)))
        s2 = secondary(prim, kind)
        if s2.get("n"):
            L.append(f"| Secondary: mean SN; median SN | {s2['meanSN']:+.3f}; {s2['medianSN']:+.3f} |\n"
                     f"| Secondary: bootstrap p clustered by decision date ({s2['clusters']} clusters) | {s2['p_cluster']:.3f} |\n"
                     f"| Secondary: Kolari and Pynnonen t (p); mean cross-correlation | {s2['kp_t']:.3f} ({s2['kp_p']:.3f}); {s2['rbar']:+.3f} |\n")
        L += t1.split_rows(prim, "direction", "Direction") + t1.split_rows(prim, "side", "Side") + t1.split_rows(prim, "tier", "Tier")
        v = t1.verdict(sp, t1.MIN_PTAB)
        L.append(f"\nRegistered outcome under Tide v1's rule: **{v}**" + (" (decides Tide v2)" if kind == "fwd" else " (secondary)") + "\n\n")
        L.append("| Holdout | Value |\n|---|---|\n" + "".join(t1.stats_rows(sh)) + "\n")
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"tide_v2_result_{dt.date.today().isoformat()}.md"
    out.write_text("".join(L))
    allev = pd.concat([f for f in frames if len(f)], ignore_index=True) if any(len(f) for f in frames) else pd.DataFrame()
    allev.to_csv(out.with_suffix(".events.csv"), index=False)
    log(f"wrote {out}")
    return out


def selftest(drift: float = 0.006) -> str:
    """Synthetic prices (no network): drift after decisions gives SUPPORT, none gives no Support; delisted names are
    found through EODHD only, and subsidiaries named in an Exhibit 21 through tier B1."""
    rng = np.random.default_rng(5)
    idx = pd.bdate_range("2011-01-03", "2026-11-30")
    tick = edgar_tickers()
    names = list(tick["title"].astype(str).head(30)) + [f"Gone Corp {i}" for i in range(5)]
    codes = list(tick["ticker"].astype(str).head(30)) + [f"GONE{i}" for i in range(5)]
    subs = {"Widget Unit SYNTH001 GmbH": codes[1], "Widget Unit SYNTH003 GmbH": codes[3]}   # B1 in the stub
    m = 100 * np.exp(np.cumsum(rng.normal(0.0002, 0.008, len(idx))))
    mt.SYN[SPY] = pd.DataFrame({"close": m, "high": m * 1.004, "low": m * 0.996}, index=idx)
    rows = []
    for k, (nm, cd) in enumerate(zip(names, codes)):
        r = rng.normal(0, 0.015, len(idx)) + 1.0 * np.log(m / np.roll(m, 1)).clip(-1, 1)
        for i in range(60):
            day = dt.date(2014, 2, 3) + dt.timedelta(days=int(rng.integers(0, 4100)))
            p = int(idx.searchsorted(pd.Timestamp(day)))
            if p + 8 < len(idx):
                s = 1 if rng.random() < 0.5 else -1
                r[p] += s * 0.05
                r[p + 2: p + 7] += s * drift                 # continuation worth trading when drift > 0
                sub = next((n for n, c in subs.items() if c == cd), None)
                rows.append(dict(trial=f"IPR{k:02d}{i:03d}", kind="fwd" if i % 3 else "institution", date=day,
                                 side="owner" if i % 2 else "petitioner", name=sub if (sub and i % 4 == 0) else nm))
        c = 50 * np.exp(np.cumsum(r))
        mt.SYN[f"{cd}.US"] = pd.DataFrame({"close": c, "high": c * 1.002, "low": c * 0.998}, index=idx)
    mt._edgar.clear()
    txt = report(pd.DataFrame(rows)).read_text()
    assert "direct, delisted" in txt, "delisted names matched through EODHD"
    assert "B1, Exhibit 21" in txt and "Tier: B1" in txt, "subsidiaries resolved through Exhibit 21"
    assert "filer number found in EDGAR's full index" in txt and "no unique filer number" in txt, "former-filer lookup"
    return txt


def main() -> None:
    if SELFTEST:
        assert "**SUPPORT** (decides Tide v2)" in selftest(0.006), "drift must give SUPPORT"
        txt = selftest(0.0)
        assert "**SUPPORT** (decides Tide v2)" not in txt and "**KILL** (decides Tide v2)" in txt, txt[:2500]
        print("tide_v2 self-test passed (drift gives SUPPORT, none gives KILL; EODHD delisted and B1 paths used)")
        return
    if not SPEC.exists():
        sys.exit("prereg/tide_v2_prereg.md does not exist: Tide v2 is a draft and nothing under it may be run")
    if not PTAB_FILE.exists():
        sys.exit("data/tide/ptab_decisions.csv does not exist")
    report(pd.read_csv(PTAB_FILE))


if __name__ == "__main__":
    main()
