"""Project Moon-T: the parent channel, tested as a trade net of costs (draft docs/drafts/moon_t_prereg_DRAFT.md;
prereg/moon_t_prereg.md once frozen). Implements the draft as amended on 29 November 2026 (home-market lines with
local benchmarks and day-0 alignment across time zones; the Databento quoted-spread variant).

Two stages, run as separate invocations so that n* is recorded before any event return is read (rule 16):

  python scripts/moon_t.py nstar   benchmark coverage, reference dispersion D (rule 13), n* -> data/moon_t/nstar.json
  python scripts/moon_t.py run     events, costs, statistics and variants -> results/moon_t_result_<date>.md
  python scripts/moon_t.py power   on the draft: D and n* for delta 0.25 and 0.30 -> data/moon_t/power.json

Both refuse real data unless prereg/moon_t_prereg.md and data/moon_t/sides.csv exist; `run` also refuses unless
nstar.json was written against the same specification hash.

Input contract, data/moon_t/sides.csv (built from the resolver outputs once the eligible count is settled; nothing
in this script resolves parties):
  forum           scotus | cafc | itc_id | itc_fd | ptab | eu (rule 2b, added 29 November 2026)
  ruling          identifier, unique within forum (ITC: "<inv>:<ID|FD>")
  inv             ITC investigation number, blank otherwise (bootstrap clusters, rule 14)
  date            decision date, YYYY-MM-DD
  side, name      party side and name as in the source
  tier            direct | A | B1 | B2 | B3 | C (rule 4; direct = the party is itself a listed issuer;
                  B3 = acquirer of a delisted party, from Wikidata)
  issuer          stable issuer identifier (LEI, CIK or EODHD code); one event per (issuer, day 0), rule 8
  lines           the issuer's lines in rule 7 order, "EXCH:CODE" separated by ";": home-market primary first,
                  then the US line (OTC and ADR included), e.g. "LSE:VOD;US:VOD"
  cik             SEC CIK if the issuer files 8-Ks (earnings screen, rule 9); blank otherwise
  fallback_lines  the parent link's lines (B1 or B2), used under rule 16a when no line in `lines` qualifies
  fallback_issuer, fallback_cik
  link_dated      False only for a GLEIF link without a relationship start date (rule 4, B2)

Environment: EODHD_API_KEY, DATABENTO_API_KEY, SEC_CONTACT, DATABENTO_MAX_USD (default 20).
RULINGS_SELFTEST=1 runs on synthetic data, asserts the pipeline's checks and writes nothing under data/ or results/.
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
DATA = SCRATCH if SELFTEST else ROOT / "data" / "moon_t"
SIDES, NSTAR = DATA / "sides.csv", DATA / "nstar.json"
EOD_CACHE, QUOTE_CACHE, EARN_CACHE = DATA / "eod", DATA / "quotes.json", DATA / "eodhd_earnings.json"

MOON_CAL = ROOT / "results" / "moon_result_2026-10-30_4.events.csv"
EARTH_CAL = [ROOT / "results" / "earth_v2_result_2026-10-31.events.csv",
             ROOT / "results" / "earth_v2_result_2026-10-31.parent_events.csv"]

HOLDOUT_START = dt.date(2023, 1, 1)               # rule 3
REACT_Z, CALM, OVERLAP, HOLD = 2.0, 0.02, 6, 5    # rules 8 and 9, as Tide
HISTORY, EST_WIN = 260, 250                       # rule 16a; market-model window for the 8a substitution test
CTRL_SPAN, CTRL_GAP = 252, 10                     # rule 13, as Tide item 6
DELTA = 0.40                                      # operator input 1 (frozen 3 Dec 2026)
Z_A, Z_B = 1.645, 0.842                           # rule 16
DRAWS, SEED = 10_000, 20261128                    # rule 14
ALPHA_FIRST = 0.025                               # rule 15: Moon-T run before Tide
TIER_RANK = {"direct": 0, "A": 1, "B1": 2, "B2": 3, "B3": 4, "C": 5}
ITC_REVIEW_DAYS = 60
SIGMA_FLOOR, ZERO_MAX = 0.002, 0.20               # rule 9 stale-price screen (29 November 2026)
DATABENTO_FROM = dt.date(2018, 5, 1)
DATABENTO_CAP = float(os.environ.get("DATABENTO_MAX_USD", "20"))
NY = ZoneInfo("America/New_York")

# Rule 8a. Fund first; the market's headline index (.INDX) is used for an event whose estimation window the fund
# does not cover. Codes marked "confirm" are unverified EODHD codes: scripts/moon_t_sides.py checks every code
# against EODHD's symbol lists (data/moon_t/bench_check.md), and the nstar stage stops if a market with events has
# neither series.
BENCH = {
    "US": ("SPY.US", "GSPC.INDX"),
    "LSE": ("ISF.LSE", "BUK100P.INDX"),       # EODHD carries no FTSE 100 index; Cboe UK 100 (price) instead
    "XETRA": ("EXS1.XETRA", "GDAXI.INDX"),
    "PA": ("CAC.PA", "FCHI.INDX"),            # Amundi CAC 40 UCITS ETF (draft of 29 November 2026)
    "AS": ("IAEX.AS", "AEX.INDX"),
    "SW": ("CSSMI.SW", "SSMI.INDX"),
    "KO": ("069500.KO", "KS200.INDX"),        # confirm index code
    "KQ": ("229200.KO", "KQ11.INDX"),         # KODEX KOSDAQ150, listed 2015 (draft of 29 November 2026); confirm index code
    "TSE": ("1306.TSE", "TOPX.INDX"),         # EODHD has no Tokyo exchange list or 1306 line; TOPIX index exists
    "HK": ("2800.HK", "HSI.INDX"),
    "TW": ("0050.TW", "TWII.INDX"),
    "SHG": ("510300.SHG", "000300.SHG"),      # confirm index code
    "SHE": ("159919.SHE", "000300.SHG"),      # confirm index code
}
EUROPE = {"LSE", "XETRA", "PA", "AS", "SW"}


def fmt(x) -> str:
    return "n/a" if x is None or not np.isfinite(x) else f"{x:+.3f}"


def pct(x) -> str:
    return "n/a" if x is None or not np.isfinite(x) else f"{100 * x:+.2f}%"


def spec_sha() -> str:
    return hashlib.sha256((SPEC if SPEC.exists() else DRAFT).read_bytes()).hexdigest()


def require_frozen() -> None:
    if SELFTEST:
        return
    if not SPEC.exists():
        sys.exit("prereg/moon_t_prereg.md does not exist: Moon-T is a draft and nothing under it may be run")
    if not SIDES.exists():
        sys.exit("data/moon_t/sides.csv does not exist: build the eligible sides before running")


def sym(line: str) -> tuple[str, str]:
    """"LSE:VOD" -> ("VOD.LSE", "LSE")."""
    ex, code = line.split(":", 1)
    return f"{code}.{ex}", ex


# ----------------------------------------------------------------------------- sides, rules 4 to 6

def load_sides() -> pd.DataFrame:
    s = pd.read_csv(SIDES, dtype=str, keep_default_na=False)
    s["date"] = pd.to_datetime(s["date"]).dt.date
    s["link_dated"] = s["link_dated"].str.lower().isin(["true", "1", "yes"])
    bad = set(s["tier"]) - set(TIER_RANK)
    if bad:
        sys.exit(f"unknown tiers in sides.csv: {sorted(bad)}")
    exch = {sym(x)[1] for col in ("lines", "fallback_lines") for v in s[col] for x in v.split(";") if x}
    if exch - set(BENCH):
        sys.exit(f"exchanges without a rule 8a benchmark: {sorted(exch - set(BENCH))}")
    return s


def resolve_tiers(s: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Rule 5: per named party the highest tier wins; disagreements (different issuers) are counted."""
    s = s.assign(rank=s["tier"].map(TIER_RANK))
    key = ["forum", "ruling", "side", "name"]
    dis = int((s.groupby(key)["issuer"].nunique() > 1).sum())
    out = s.sort_values("rank", kind="stable").drop_duplicates(key, keep="first").drop(columns="rank")
    return out.reset_index(drop=True), {"named parties with tiers naming different issuers (highest tier kept)": dis}


def calibration_set() -> set[tuple[str, dt.date]]:
    """Rule 6: Moon run 4's 37 events and every Earth v2 event with a computed window (both arms), whose returns
    have been reported; US lines, keyed "CODE.US"."""
    if SELFTEST:
        return set()
    cal = set()
    m = pd.read_csv(MOON_CAL)
    m = m[m["status"] == "ok"]
    cal |= {(f"{t}.US", pd.Timestamp(d).date()) for t, d in zip(m["ticker"], m["date"])}
    for f in EARTH_CAL:
        e = pd.read_csv(f)
        e = e[e["status"] == "ok"]
        cal |= {(f"{t}.US", pd.Timestamp(d).date()) for t, d in zip(e["ticker"], e["date"])}
    return cal


# ----------------------------------------------------------------------------- EODHD prices and earnings (rules 7, 9)

SYN: dict[str, pd.DataFrame] = {}
SYN_EARN: dict[str, set] = {}
EMPTY = pd.DataFrame(columns=["close", "high", "low"])


def eod_history(s: str) -> pd.DataFrame:
    if SELFTEST:
        return SYN.get(s, EMPTY)
    EOD_CACHE.mkdir(parents=True, exist_ok=True)
    f = EOD_CACHE / f"{s}.csv.gz"
    if f.exists():
        return pd.read_csv(f, index_col=0, parse_dates=True)
    key = os.environ.get("EODHD_API_KEY", "")
    if not key:
        sys.exit("EODHD_API_KEY is not set")
    df = EMPTY
    for attempt in range(4):
        try:
            r = requests.get(f"https://eodhd.com/api/eod/{s}",
                             params={"api_token": key, "fmt": "json", "period": "d", "from": "2003-01-01"}, timeout=60)
            if r.status_code == 404:
                break
            r.raise_for_status()
            j = pd.DataFrame(r.json())
            if not j.empty:
                j.index = pd.to_datetime(j["date"])
                adj = (j["adjusted_close"] / j["close"]).replace([np.inf, -np.inf], np.nan)
                df = pd.DataFrame({"close": j["adjusted_close"], "high": j["high"] * adj, "low": j["low"] * adj}).dropna()
            break
        except Exception as exc:  # noqa: BLE001
            log(f"EODHD {s} attempt {attempt}: {str(exc)[:80]}")
            time.sleep(3 * (attempt + 1))
    df.to_csv(f, compression="gzip")
    return df


_earn_store: dict | None = None
EARN_FAIL: dict[str, int] = {}
_earn_failed: set[str] = set()      # failed this run: not retried, and not written to the cache as an empty calendar


def eodhd_earnings(s: str) -> set[dt.date]:
    """Results announcements on EODHD's earnings calendar (rule 9, non-US filers)."""
    global _earn_store
    if SELFTEST:
        return SYN_EARN.get(s, set())
    if _earn_store is None:
        _earn_store = json.loads(EARN_CACHE.read_text()) if EARN_CACHE.exists() else {}
    if s in _earn_failed:
        return set()
    if s not in _earn_store:
        out = []
        try:
            r = requests.get("https://eodhd.com/api/calendar/earnings",
                             params={"api_token": os.environ.get("EODHD_API_KEY", ""), "fmt": "json", "symbols": s,
                                     "from": "2003-01-01", "to": dt.date.today().isoformat()}, timeout=60)
            r.raise_for_status()
            out = sorted({e["report_date"] for e in r.json().get("earnings", []) if e.get("report_date")})
        except Exception as exc:  # noqa: BLE001
            log(f"EODHD earnings {s}: {str(exc)[:80]}")
            key = str(exc)[:3]
            EARN_FAIL[key] = EARN_FAIL.get(key, 0) + 1
            _earn_failed.add(s)
            return set()                       # not cached: a failed lookup is not an empty calendar
        _earn_store[s] = out
        EARN_CACHE.parent.mkdir(parents=True, exist_ok=True)
        EARN_CACHE.write_text(json.dumps(_earn_store))
    return {dt.date.fromisoformat(d) for d in _earn_store[s]}


_edgar: dict[str, set] = {}
SEC_FAIL: list[str] = []          # CIKs whose 8-K lookup failed: unscreened for earnings, reported


def us_filer_earnings(cik: str) -> set[dt.date]:
    if cik not in _edgar:
        if SELFTEST:
            rng = np.random.default_rng(int(cik))
            _edgar[cik] = {dt.date(2005, 1, 20) + dt.timedelta(days=int(x)) for x in np.arange(0, 7800, 91) + rng.integers(0, 5)}
        else:
            try:
                _edgar[cik] = earnings_dates(f"{int(cik):010d}")  # EDGAR needs the 10-digit CIK
            except Exception as exc:  # noqa: BLE001
                log(f"earnings dates failed for {cik}: {str(exc)[:80]}")
                SEC_FAIL.append(str(cik))
                _edgar[cik] = set()
    return _edgar[cik]


def near_local(day: pd.Timestamp, dates: set[dt.date], idx: pd.DatetimeIndex, n: int = 2) -> bool:
    p = idx.searchsorted(day)
    for d in dates:
        if abs((day.date() - d).days) <= 10 and abs(int(idx.searchsorted(pd.Timestamp(d))) - p) <= n:
            return True
    return False


# ----------------------------------------------------------------------------- per-line market model (rules 8a, 9)

class Line:
    """A traded line with abnormal returns against its market's benchmark: the fund model by default, the index model
    for an event whose estimation window the fund does not cover (rule 8a)."""

    def __init__(self, s: str, ex: str, hist: dict):
        self.s, self.ex = s, ex
        self.px = hist[s]["close"]
        self.idx = self.px.index
        self.models = {}
        for kind, b in zip(("fund", "index"), BENCH[ex]):
            h = hist.get(b, EMPTY)
            if not len(h):
                continue
            j = pd.concat([self.px.rename("x"), h["close"].rename("m")], axis=1, join="inner").dropna()
            if len(j) < 400:
                continue
            ar = rolling_ar(j[["x"]], j["m"]).get("x")
            if ar is None:
                continue
            mret = np.log(j["m"]).diff()
            r = np.log(j["x"]).diff()
            beta = (r.rolling(250, min_periods=200).cov(mret) / mret.rolling(250, min_periods=200).var()).shift(1)
            zero = (r == 0).astype(float).rolling(60, min_periods=40).mean().shift(1)     # stale-price share to day -1
            self.models[kind] = dict(ar=ar, mret=mret, beta=beta, bench=b, zero=zero)

    def model_for(self, day0: pd.Timestamp):
        for kind in ("fund", "index"):
            m = self.models.get(kind)
            if m is not None and int(m["ar"].index.searchsorted(day0)) >= EST_WIN:
                return kind, m
        return None, None


def first_session(line_idx: pd.DatetimeIndex, ex: str, forum: str, decided: dt.date) -> int:
    """Rule 8b: the first session of the line's own market that opens after publication. Same day for US lines and
    for European lines on EU judgments; otherwise the next local session."""
    same_day = ex == "US" or (ex in EUROPE and forum == "eu")
    return int(line_idx.searchsorted(pd.Timestamp(decided if same_day else decided + dt.timedelta(days=1))))


def reaction(line: Line, day0: pd.Timestamp, cik: str) -> dict | None:
    kind, m = line.model_for(day0)
    if m is None:
        return None
    ar = m["ar"]
    idx = ar.index
    pos = int(idx.searchsorted(day0))
    if pos < 1 or pos >= len(idx) or idx[pos] != day0 or pos + 2 + HOLD >= len(idx):
        return None
    a, sg = ar["ar"].values, ar["sigma"].values
    if not np.isfinite(sg[pos]) or sg[pos] <= 0:
        return None
    R = a[pos] + a[pos + 1]
    z = R / (sg[pos] * math.sqrt(2))
    s0, s1 = float(m["mret"].get(idx[pos], np.nan)), float(m["mret"].get(idx[pos + 1], np.nan))
    calm = np.isfinite(s0) and np.isfinite(s1) and abs(s0) <= CALM and abs(s1) <= CALM
    zero_share = float(m["zero"].get(idx[pos], np.nan))
    usable = sg[pos] >= SIGMA_FLOOR and np.isfinite(zero_share) and zero_share < ZERO_MAX      # stale-price screen
    if cik:                                    # rule 9 as amended: only US filers are screened for earnings
        ed = us_filer_earnings(cik)
        earn = near_earnings(idx[pos].date(), ed) or near_earnings(idx[pos + 1].date(), ed)
    else:
        earn = None
    return dict(model=kind, bench=m["bench"], pos=pos, R=R, z=z, sigma=float(sg[pos]), calm=calm, earn=earn,
                zero_share=zero_share, usable=bool(usable),
                reacting=bool(usable and abs(z) >= REACT_Z and calm and not earn), a=a, idx=idx,
                beta=float(m["beta"].get(idx[pos], np.nan)))


# ----------------------------------------------------------------------------- event placement (rules 7, 8, 8b, 16a)

def place_events(s: pd.DataFrame, lines: dict[str, Line], us_only: bool = False,
                 shift_days: dict[str, int] | None = None) -> tuple[pd.DataFrame, dict]:
    """Chooses the line, sets day 0 and keeps one event per (issuer, day 0). Reads no return."""
    notes: dict[str, int] = {}

    def bump(k: str, n: int = 1) -> None:
        notes[k] = notes.get(k, 0) + n

    rows = []
    for r in s.itertuples(index=False):
        decided = r.date + dt.timedelta(days=(shift_days or {}).get(r.forum, 0))
        chosen = None
        for group, issuer, cik, label in ((r.lines, r.issuer, r.cik, r.tier),
                                          (r.fallback_lines, r.fallback_issuer, r.fallback_cik, f"{r.tier}>fallback")):
            for ln in [x for x in group.split(";") if x]:
                s_, ex = sym(ln)
                if us_only and ex != "US":
                    continue
                L = lines.get(s_)
                if L is None:
                    continue
                pos = first_session(L.idx, ex, r.forum, decided)
                if HISTORY <= pos < len(L.idx) and (L.idx[pos] - pd.Timestamp(decided)).days <= 7:
                    chosen = (s_, ex, issuer, cik, label, L.idx[pos], group)
                    break
            if chosen:
                break
        if not chosen:
            bump("no line with a session on day 0 and 260 prior sessions (rules 7 and 16a)")
            continue
        s_, ex, issuer, cik, label, d0, group = chosen
        if label.endswith(">fallback"):
            bump("party's own lines unusable; parent link used (rule 16a)")
        if ex != "US":
            bump(f"home-market line used: {ex}")
        rows.append(dict(forum=r.forum, ruling=r.ruling, inv=r.inv, decision_date=r.date, side=r.side, name=r.name,
                         tier=label, issuer=issuer, line=s_, exchange=ex, cik=cik, link_dated=bool(r.link_dated), day0=d0,
                         lines_all=f"{r.lines};{r.fallback_lines}".strip(";")))
    ev = pd.DataFrame(rows)
    if ev.empty:
        return ev, notes
    out = []
    for _, g in ev.groupby("issuer"):           # rule 8: one event per (issuer, day 0); overlap per issuer
        last = None                              # (day 0, line) of the last kept event
        for d0, gg in g.sort_values("day0").groupby("day0", sort=True):
            if gg["side"].nunique() > 1 and gg["ruling"].nunique() == 1:
                bump("same issuer on both sides of one decision")
                continue
            keep = gg.assign(rank=gg["tier"].str.split(">").str[0].map(TIER_RANK)).sort_values("rank").iloc[0]
            if last is not None:
                idx = lines[keep["line"]].idx      # sessions counted on the later event's line
                if int(idx.searchsorted(d0)) - int(idx.searchsorted(last)) <= OVERLAP:
                    bump("overlapping event (rule 8)")
                    continue
            last = d0
            row = keep.drop(labels=["rank"]).to_dict()
            row["inv_all"] = ";".join(sorted({x for x in gg["inv"] if x}))
            row["rulings_all"] = ";".join(sorted({f"{a}:{b}" for a, b in zip(gg["forum"], gg["ruling"])}))
            row["us_codes"] = ";".join(sorted({c for x in gg["lines_all"] for c in x.split(";") if c.startswith("US:")}))
            if len(gg) > 1:
                bump("rows merged into one event per (issuer, day 0)", len(gg) - 1)
            out.append(row)
    out = pd.DataFrame(out)
    out["day0"] = pd.to_datetime(out["day0"])
    return out, notes


def load_lines(s: pd.DataFrame) -> tuple[dict[str, Line], dict, dict]:
    syms = {sym(x) for col in ("lines", "fallback_lines") for v in s[col] for x in v.split(";") if x}
    bench_syms = {b for ex in {e for _, e in syms} for b in BENCH[ex]}
    hist = {x: eod_history(x) for x in sorted({a for a, _ in syms} | bench_syms)}
    lines = {a: Line(a, ex, hist) for a, ex in syms if len(hist.get(a, EMPTY))}
    cover = {}
    for ex in sorted({e for _, e in syms}):
        f, i = BENCH[ex]
        hf, hi = hist.get(f, EMPTY), hist.get(i, EMPTY)
        cover[ex] = dict(fund=f, fund_rows=len(hf), fund_first=str(hf.index.min().date()) if len(hf) else "",
                         index=i, index_rows=len(hi), index_first=str(hi.index.min().date()) if len(hi) else "")
    hl = {x: h.rename(columns={"high": "High", "low": "Low"})[["High", "Low"]] for x, h in hist.items() if len(h)}
    return lines, cover, hl


# ----------------------------------------------------------------------------- stage 1: coverage, D and n*

def stage_nstar(power: bool = False) -> None:  # noqa: C901
    """With power=True (on the draft, before the freeze): the same D, reported for delta 0.25 and 0.30 in
    data/moon_t/power.json; nstar.json is not written. Reads control-day returns only, never an event return."""
    if not power:
        require_frozen()
    elif not SIDES.exists():
        sys.exit("data/moon_t/sides.csv does not exist: run scripts/moon_t_sides.py first")
    s, _ = resolve_tiers(load_sides())
    lines, cover, _ = load_lines(s)
    ev, notes = place_events(s, lines)
    NSTAR.parent.mkdir(parents=True, exist_ok=True)
    missing = sorted(ex for ex in set(ev["exchange"]) if not cover[ex]["fund_rows"] and not cover[ex]["index_rows"])
    if missing:
        NSTAR.with_name("benchmark_coverage.json").write_text(json.dumps(cover, indent=2))
        if not power:
            sys.exit(f"no rule 8a benchmark series for markets with events: {missing}; see benchmark_coverage.json")
        log(f"power: markets without a benchmark series are left out: {missing}")
    vals, seen, diag = [], set(), []
    for (ln, cik), g in ev.groupby(["line", "cik"]):
        L = lines[ln]
        rpos = [int(L.idx.searchsorted(d)) for d in g["day0"]]
        for p0 in rpos:
            for q in range(max(1, p0 - CTRL_SPAN), min(len(L.idx) - HOLD - 3, p0 + CTRL_SPAN)):
                if (ln, q) in seen or any(abs(q - rp) <= CTRL_GAP for rp in rpos):
                    continue
                seen.add((ln, q))
                x = reaction(L, L.idx[q], cik)
                if x is None or not x["reacting"]:
                    continue
                a, p = x["a"], x["pos"]
                vals.append(float(np.sign(x["R"]) * a[p + 2: p + 2 + HOLD].sum()) / (x["sigma"] * math.sqrt(HOLD)))
                diag.append((ln, str(L.idx[q].date()), x["sigma"], x["zero_share"], vals[-1]))
    v = np.asarray(vals)
    D = float(np.std(v, ddof=1)) if len(v) > 1 else float("nan")
    nstar = int(math.ceil(((Z_A + Z_B) * D / DELTA) ** 2)) if np.isfinite(D) else None
    rec = dict(spec_sha256=spec_sha(), computed_utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               delta=DELTA, control_days=int(len(v)), D=D, nstar=nstar, events_placed=int(len(ev)),
               events_by_exchange=ev["exchange"].value_counts().to_dict(),
               events_by_forum=ev["forum"].value_counts().to_dict(), benchmark_coverage=cover,
               markets_without_benchmark=missing, notes=notes, sec_earnings_failures=sorted(set(SEC_FAIL)))
    if power:
        rec.pop("nstar")
        rec["nstar_by_delta"] = {str(d): (int(math.ceil(((Z_A + Z_B) * D / d) ** 2)) if np.isfinite(D) else None)
                                 for d in (0.25, 0.30)}
        rec["control_day_reaction_rate"] = float(len(v) / max(len(seen), 1))
        d = pd.DataFrame(diag, columns=["line", "date", "sigma", "zero_share", "value"])
        q = [0.001, 0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99, 0.999]
        rec["control_value_quantiles"] = {str(k): float(x) for k, x in zip(q, np.quantile(v, q))} if len(v) else {}
        rec["control_sigma_quantiles"] = {str(k): float(x) for k, x in zip(q, np.quantile(d["sigma"], q))} if len(d) else {}
        mad = float(np.median(np.abs(v - np.median(v))) * 1.4826) if len(v) else float("nan")
        rec["D_robust_MAD"] = mad
        screens = {}
        for name, keep in (("sigma >= 0.002 (now applied in rule 9; kept for comparison)", d["sigma"] >= 0.002),
                           ("zero-return share < 0.2", d["zero_share"].fillna(1) < 0.2),
                           ("both", (d["sigma"] >= 0.002) & (d["zero_share"].fillna(1) < 0.2))):
            vv = d.loc[keep, "value"].values
            Dk = float(np.std(vv, ddof=1)) if len(vv) > 1 else float("nan")
            screens[name] = dict(control_days=int(len(vv)), lines=int(d.loc[keep, "line"].nunique()), D=Dk,
                                 nstar_by_delta={str(dd): (int(math.ceil(((Z_A + Z_B) * Dk / dd) ** 2)) if np.isfinite(Dk) else None)
                                                 for dd in (0.25, 0.30)})
        rec["candidate_stale_price_screens"] = screens
        top = d.reindex(d["value"].abs().sort_values(ascending=False).index).head(25)
        rec["largest_control_values"] = top.to_dict("records")
        rec["earnings_lookup_failures"] = EARN_FAIL
        ev[["forum", "ruling", "decision_date", "issuer", "line", "exchange", "tier", "day0"]].to_csv(
            NSTAR.with_name("events_placed.csv"), index=False)     # positions only, no return
        rec["note"] = ("power analysis on the draft: no event return read. Reacting events needed = n*; placed events "
                       "times the reaction rate gives the expected reacting count (Earth's rate was about 6 per cent).")
        out = NSTAR.with_name("power.json")
        out.write_text(json.dumps(rec, indent=2, default=str))
        log(f"power: D {D:.4f} on {len(v)} control days; n* {rec['nstar_by_delta']}; events placed {len(ev)} -> {out}")
        return
    NSTAR.write_text(json.dumps(rec, indent=2, default=str))
    log(f"n* record: D {D:.4f} on {len(v)} control days, n* {nstar} -> {NSTAR}")


# ----------------------------------------------------------------------------- stage 2: returns (rules 9 to 12)

def event_returns(ev: pd.DataFrame, lines: dict[str, Line], hl: dict) -> pd.DataFrame:
    for x, f in hl.items():
        cost_gate._cache[x] = f            # the cost gate reads EODHD high and low
    rows = []
    for r in ev.to_dict("records"):
        x = reaction(lines[r["line"]], r["day0"], r["cik"])
        if x is None:
            r["status"] = "window incomplete or no benchmark model"
            rows.append(r)
            continue
        r.update(status="ok" if x["usable"] else "stale price (rule 9 screen)", model=x["model"], benchmark=x["bench"],
                 z=x["z"], sigma=x["sigma"], calm=x["calm"], zero_share=x["zero_share"],
                 earnings_screened=x["earn"] is not None, reacting=x["reacting"])
        if x["reacting"]:
            a, p, idx = x["a"], x["pos"], x["idx"]
            G = float(np.sign(x["R"]) * a[p + 2: p + 2 + HOLD].sum())
            b = x["beta"]
            c = cost_gate.round_trip([(r["line"], 1.0), (x["bench"], b)], r["day0"].date()) if np.isfinite(b) else float("nan")
            scale = x["sigma"] * math.sqrt(HOLD)
            N = G - c if np.isfinite(c) else float("nan")
            r.update(direction="long" if x["R"] > 0 else "short", G=G, beta=b, cost=c, N=N, SG=G / scale, SN=N / scale,
                     entry=idx[p + 1].date(), exit=idx[p + 1 + HOLD].date())
        rows.append(r)
    out = pd.DataFrame(rows)
    out["day0"] = pd.to_datetime(out["day0"]).dt.date
    if "reacting" not in out:
        out["reacting"] = False
    out["reacting"] = out["reacting"].fillna(False).astype(bool)
    return out


# ----------------------------------------------------------------------------- inference (rules 14 to 18)

def clusters(df: pd.DataFrame, by: str = "date") -> np.ndarray:
    """Union-find: events sharing a decision (its date or identifier) or (ITC) an investigation are one cluster;
    by="issuer" for the parent-firm variant."""
    n = len(df)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    keys: dict[str, int] = {}
    for i, r in enumerate(df.itertuples(index=False)):
        ks = ([f"t:{r.issuer}"] if by == "issuer" else
              [f"d:{r.decision_date}"] + [f"r:{x}" for x in str(r.rulings_all).split(";") if x]
              + [f"i:{x}" for x in str(r.inv_all).split(";") if x])     # rule 14: by decision, not day 0
        for k in ks:
            if k in keys:
                a, b = find(i), find(keys[k])
                if a != b:
                    parent[b] = a
            else:
                keys[k] = i
    _, lab = np.unique([find(i) for i in range(n)], return_inverse=True)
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
    if n < 3 or not np.isfinite(rbar) or 1 + (n - 1) * rbar <= 0:
        return float("nan"), float("nan")
    t = v.mean() / (v.std(ddof=1) / math.sqrt(n)) * math.sqrt(max(1 - rbar, 0) / (1 + (n - 1) * rbar))
    return t, 0.5 * math.erfc(t / math.sqrt(2))


def mean_cross_corr(lines: dict[str, Line], syms: list[str]) -> float:
    cols = {}
    for x in syms:
        m = lines[x].models.get("fund") or lines[x].models.get("index")
        if m is not None:
            cols[x] = m["ar"]["ar"]
    if len(cols) < 2:
        return float("nan")
    c = pd.DataFrame(cols).corr(min_periods=250).values
    off = c[~np.eye(len(c), dtype=bool)]
    off = off[np.isfinite(off)]
    return float(off.mean()) if len(off) else float("nan")


def stats(df: pd.DataFrame, by: str = "date", col: str = "SN") -> dict:
    if df is None or df.empty or col not in df:
        return dict(n=0)
    ok = df[np.isfinite(df[col].astype(float))]
    n = len(ok)
    if n == 0:
        return dict(n=0)
    v = ok[col].values.astype(float)
    k = max(2, math.ceil(0.05 * n))          # rule 17, as Tide: at least two events removed
    lab = clusters(ok, by)
    return dict(n=n, clusters=int(lab.max() + 1), mean=float(v.mean()), median=float(np.median(v)),
                trimmed=float(np.sort(v)[:-k].mean()) if n > k else float("nan"), k_trim=k,
                p=cluster_bootstrap_p(v, lab), hit=float((v > 0).mean()))


def verdict(sn: dict, sg: dict, nstar: int) -> str:
    """Rules 17 and 18 at the Holm level for Moon-T run before Tide (rule 15)."""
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

def _close_window(d: dt.date) -> tuple[str, str]:
    a = dt.datetime.combine(d, dt.time(15, 30), NY).astimezone(dt.timezone.utc)
    b = dt.datetime.combine(d, dt.time(16, 0), NY).astimezone(dt.timezone.utc)
    return a.strftime("%Y-%m-%dT%H:%M"), b.strftime("%Y-%m-%dT%H:%M")


def quoted_spreads(reqs: list[tuple[str, dt.date]]) -> tuple[dict, str]:
    """Median (ask - bid) / mid over 15:30 to 16:00 New York time, per (code, day), from XNAS.ITCH bbo-1m."""
    if SELFTEST:
        rng = np.random.default_rng(3)
        return {k: float(rng.uniform(0.0005, 0.004)) for k in reqs}, "run on synthetic quotes"
    key = os.environ.get("DATABENTO_API_KEY", "")
    if not key:
        return {}, "not run: DATABENTO_API_KEY is not set"
    import databento as db  # noqa: PLC0415
    client = db.Historical(key)
    cache = json.loads(QUOTE_CACHE.read_text()) if QUOTE_CACHE.exists() else {}
    todo = [k for k in reqs if f"{k[0]}|{k[1]}" not in cache]
    est = 0.0
    for c, d in todo:
        a, b = _close_window(d)
        try:
            est += float(client.metadata.get_cost(dataset="XNAS.ITCH", schema="bbo-1m", symbols=[c.replace("-", ".")], start=a, end=b))
        except Exception as exc:  # noqa: BLE001
            log(f"Databento cost estimate failed for {c} {d}: {str(exc)[:80]}")
    if est > DATABENTO_CAP:
        return {}, f"not run: estimated Databento cost US${est:.2f} is above the cap of US${DATABENTO_CAP:.2f}"
    for c, d in todo:
        a, b = _close_window(d)
        val = float("nan")
        try:
            q = client.timeseries.get_range(dataset="XNAS.ITCH", schema="bbo-1m", symbols=[c.replace("-", ".")], start=a, end=b).to_df()
            if len(q):
                bid, ask = q["bid_px_00"].astype(float), q["ask_px_00"].astype(float)
                ok = (bid > 0) & (ask >= bid)
                if ok.any():
                    val = float((((ask - bid) / ((ask + bid) / 2))[ok]).median())
        except Exception as exc:  # noqa: BLE001
            log(f"Databento quotes failed for {c} {d}: {str(exc)[:80]}")
        cache[f"{c}|{d}"] = val
    QUOTE_CACHE.parent.mkdir(parents=True, exist_ok=True)
    QUOTE_CACHE.write_text(json.dumps(cache))
    return ({k: cache.get(f"{k[0]}|{k[1]}", float("nan")) for k in reqs},
            f"run; estimated cost of new requests US${est:.2f} (cap US${DATABENTO_CAP:.2f})")


def stage_dbcost() -> None:
    """Upper bound on the quoted-spread variant's Databento cost, before the freeze: every placed event on a US line
    with entry on or after 1 May 2018 (reacting or not, so no event return is read), its entry and exit sessions and
    SPY's, priced with Databento's free cost endpoint. Writes data/moon_t/databento_estimate.json."""
    if not SIDES.exists():
        sys.exit("data/moon_t/sides.csv does not exist")
    key = os.environ.get("DATABENTO_API_KEY", "")
    s, _ = resolve_tiers(load_sides())
    lines, _, _ = load_lines(s)
    ev, _ = place_events(s, lines)
    us = ev[ev["exchange"] == "US"]
    reqs = set()
    for r in us.itertuples(index=False):
        idx = lines[r.line].idx
        p = int(idx.searchsorted(r.day0))
        if p + 1 + HOLD >= len(idx):
            continue
        entry, exit_ = idx[p + 1].date(), idx[p + 1 + HOLD].date()
        if entry < DATABENTO_FROM:
            continue
        code = r.line.rsplit(".", 1)[0]
        reqs |= {(code, entry), (code, exit_), ("SPY", entry), ("SPY", exit_)}
    by_day: dict[dt.date, list[str]] = {}
    for c, d in reqs:
        by_day.setdefault(d, []).append(c.replace("-", "."))
    rec = dict(computed_utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), events_us_from_2018=0,
               symbol_days=len(reqs), days=len(by_day), cap_usd=DATABENTO_CAP)
    rec["events_us_from_2018"] = int(sum(1 for c, d in reqs if c != "SPY") // 2)
    if not key:
        rec["status"] = "not estimated: DATABENTO_API_KEY is not set"
    else:
        import databento as db  # noqa: PLC0415
        client = db.Historical(key)
        total, failed = 0.0, 0
        for d, syms in sorted(by_day.items()):
            a, b = _close_window(d)
            try:
                total += float(client.metadata.get_cost(dataset="XNAS.ITCH", schema="bbo-1m", symbols=sorted(set(syms)), start=a, end=b))
            except Exception as exc:  # noqa: BLE001
                failed += 1
                if failed <= 5:
                    log(f"Databento cost estimate failed for {d}: {str(exc)[:100]}")
        rate = 0.06
        rec.update(status="estimated", upper_bound_usd=round(total, 4), failed_days=failed,
                   expected_usd_at_6pct_reaction=round(total * rate, 4),
                   note="Upper bound prices every placed US event; the run downloads only reacting confirmatory events "
                        "(Earth's reaction rate was about 6 per cent).")
    out = DATA / "databento_estimate.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rec, indent=2))
    log(f"Databento estimate: {rec}")


def quoted_variant(conf: pd.DataFrame) -> tuple[pd.DataFrame, str]:
    if conf.empty or "SN" not in conf:
        return conf.iloc[0:0], "no events"
    e = conf[(conf["exchange"] == "US") & (conf["benchmark"] == "SPY.US") & (conf["entry"] >= DATABENTO_FROM)
             & np.isfinite(conf["SN"].astype(float))].copy()
    if e.empty:
        return e, "no US-line events with entry on or after 1 May 2018"
    e["code"] = e["line"].str.rsplit(".", n=1).str[0]
    reqs = sorted({(c, d) for c, d in zip(e["code"], e["entry"])} | {(c, d) for c, d in zip(e["code"], e["exit"])}
                  | {("SPY", d) for d in e["entry"]} | {("SPY", d) for d in e["exit"]})
    q, note = quoted_spreads(reqs)
    if not q:
        return e.iloc[0:0], note
    qc = []
    for r in e.itertuples(index=False):
        s = [q.get((r.code, r.entry)), q.get((r.code, r.exit)), q.get(("SPY", r.entry)), q.get(("SPY", r.exit))]
        qc.append(s[0] + s[1] + abs(r.beta) * (s[2] + s[3]) if all(x is not None and np.isfinite(x) for x in s) else float("nan"))
    e["cost_quoted"] = qc
    e["SNq"] = (e["G"] - e["cost_quoted"]) / (e["sigma"] * math.sqrt(HOLD))
    return e[np.isfinite(e["SNq"])], note


# ----------------------------------------------------------------------------- report

HEAD = "| Sample | Events (clusters) | Mean | Median | Mean without largest 5% | Bootstrap p |\n|---|---|---|---|---|---|\n"


def srow(label: str, s: dict) -> str:
    if not s.get("n"):
        return f"| {label} | 0 | | | | |\n"
    return f"| {label} | {s['n']} ({s['clusters']}) | {fmt(s['mean'])} | {fmt(s['median'])} | {fmt(s['trimmed'])} | {s['p']:.3f} |\n"


def counts(d: dict) -> str:
    return "; ".join(f"{k} ({n})" for k, n in d.items()) or "none"


def is_calibration(r, cal: set) -> bool:
    """Rule 6: any of the issuer's US lines with the decision date or day 0 among the seen events (an issuer now
    traded on its home-market line was seen by Earth v2 on its US line)."""
    codes = {f"{c.split(':', 1)[1]}.US" for c in str(r["us_codes"]).split(";") if c} | {r["line"]}
    dates = {r["decision_date"], r["day0"]}
    return any((c, d) in cal for c in codes for d in dates)


def confirmatory(ev: pd.DataFrame, cal: set) -> tuple[pd.DataFrame, pd.DataFrame]:
    ev["calibration"] = [is_calibration(r, cal) for r in ev.to_dict("records")]
    ev["sample"] = np.where(pd.to_datetime(ev["decision_date"]).dt.date >= HOLDOUT_START, "holdout", "primary")   # rule 3
    react = ev[ev["reacting"]].copy()
    return react, react[~react["calibration"] & react["link_dated"]]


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
    lines, cover, hl = load_lines(s)
    cal = calibration_set()
    ev, notes = place_events(s, lines)
    ev = event_returns(ev, lines, hl)
    react, conf = confirmatory(ev, cal)
    prim, hold = conf[conf["sample"] == "primary"], conf[conf["sample"] == "holdout"]
    sn, sg = stats(prim), stats(prim, col="SG")
    v = verdict(sn, sg, nstar)
    rbar = mean_cross_corr(lines, sorted(set(prim["line"])))
    kp_t, kp_p = kolari_pynnonen(prim["SN"].values.astype(float) if len(prim) else np.array([]), rbar)
    L = ["# Result: Project Moon-T (the parent channel, tested as a trade net of costs)\n\n",
         f"Run {dt.date.today().isoformat()} against {'prereg/moon_t_prereg.md' if SPEC.exists() else 'the DRAFT (self-test)'}, "
         f"SHA-256 {spec_sha()}. n* recorded {rec['computed_utc']} before any event return: D = {rec['D']:.4f} on "
         f"{rec['control_days']} control days, delta {rec['delta']}, n* = {nstar}.\n\n",
         "## Counts\n\n",
         f"- Input rows {len(raw)}; named parties after rule 5: {len(s)}; events placed: {len(ev)}; with a usable "
         f"window: {int((ev['status'] == 'ok').sum())}; reacting: {len(react)}.\n",
         f"- Exclusions, merges and line choices: {counts({**tnotes, **notes})}.\n",
         f"- Window status: {counts(ev['status'].value_counts().to_dict())}.\n",
         f"- Benchmark model used (rule 8a): {counts(ev['model'].value_counts().to_dict()) if 'model' in ev else 'none'}.\n",
         f"- Reacting calibration events (rule 6): {int(react['calibration'].sum())}; GLEIF links without start dates: "
         f"{int((~react['link_dated']).sum())}.\n",
         f"- Confirmatory reacting events: primary {len(prim)} (with costs {sn.get('n', 0)}), holdout {len(hold)}; "
         f"by exchange: {counts(prim['exchange'].value_counts().to_dict())}.\n",
         f"- Deployability (operator input 2, at least 25 a year): confirmatory reacting events with costs per year "
         f"{counts(prim[np.isfinite(prim['SN'].astype(float))].groupby(pd.to_datetime(prim['decision_date']).dt.year).size().to_dict()) if len(prim) and 'SN' in prim else 'none'}.\n\n",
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

    L += ["## Variants (rule 20; reported, never deciding)\n\n", HEAD]
    ev_us, _ = place_events(s, lines, us_only=True)
    if len(ev_us):
        ev_us = event_returns(ev_us, lines, hl)
        _, conf_us = confirmatory(ev_us, cal)
        L.append(srow("US lines only (rule 7 before the 29 November amendment)", stats(conf_us[conf_us["sample"] == "primary"])))
    for key, g in prim.groupby("exchange"):
        L.append(srow(f"Exchange: {key}", stats(g)))
    for key, g in prim.groupby("forum"):
        L.append(srow(f"Forum: {key}", stats(g)))
    if len(prim):
        for key, g in prim.groupby(prim["tier"].str.split(">").str[0]):
            L.append(srow(f"Tier: {key}", stats(g)))
        L.append(srow("Long only", stats(prim[prim["direction"] == "long"])))
    L.append(srow("Directly listed parties", stats(prim[prim["tier"] == "direct"])))
    L.append(srow("Parent-resolved parties", stats(prim[prim["tier"] != "direct"])))
    L.append(srow("Raw (unscaled) N", stats(prim, col="N")))
    if len(prim) and "earnings_screened" in prim:
        L.append(srow("Earnings-screened issuers only (US filers; rule 9 as amended)", stats(prim[prim["earnings_screened"] == True])))  # noqa: E712
    L.append(srow("Calibration events alone", stats(react[react["calibration"]])))
    L.append(srow("GLEIF links without start dates", stats(react[~react["link_dated"] & ~react["calibration"]])))
    L.append(srow("Bootstrap clustered by parent firm", stats(prim, by="issuer")))
    L.append(srow("At most five events per parent", stats(prim.sort_values("day0").groupby("issuer").head(5))))
    itc = s[s["forum"] == "itc_fd"]
    if len(itc):
        ev2, _ = place_events(itc, lines, shift_days={"itc_fd": ITC_REVIEW_DAYS})
        if len(ev2):
            ev2 = event_returns(ev2, lines, hl)
            _, c2 = confirmatory(ev2, cal)
            L.append(srow("ITC final determinations at the end of Presidential review", stats(c2[c2["sample"] == "primary"])))
    qv, qnote = quoted_variant(prim)
    L.append(f"\nQuoted-spread cost (Databento, US exchange lines, entries from 1 May 2018): {qnote}.\n\n")
    if len(qv):
        L += [HEAD, srow("Same events, Corwin and Schultz cost", stats(qv)), srow("Same events, quoted cost", stats(qv, col="SNq")),
              f"\nMedian round-trip cost: Corwin and Schultz {pct(float(qv['cost'].median()))}; quoted {pct(float(qv['cost_quoted'].median()))}.\n\n"]
    L.append("## Benchmark coverage (rule 8a)\n\n| Market | Fund (rows, first) | Index (rows, first) |\n|---|---|---|\n"
             + "".join(f"| {ex} | {c['fund']} ({c['fund_rows']}, {c['fund_first']}) | {c['index']} ({c['index_rows']}, {c['index_first']}) |\n"
                       for ex, c in cover.items()))
    L.append("\n## Limitations\n\nAs the specification's pre-mortem: survivorship in EODHD's delisted coverage; GLEIF relationship "
             "periods; entry at the close of day +1; no borrow cost; common industry shocks across dates not modelled; Tier C "
             "ownership recall; acquirer completion dates; thin ADR and OTC lines; parent concentration; home-market lines "
             "unhedged for currency, with benchmark funds of differing tracking quality and a session's lag on US decisions.\n")
    out = result_path("moon_t")
    out.write_text("".join(L))
    ev.to_csv(out.with_suffix(".events.csv"), index=False)
    log(f"wrote {out}")
    return v, ev


# ----------------------------------------------------------------------------- self-test

def synthetic(drift: float, seed: int = 11) -> None:
    """Synthetic sides and prices on two calendars (US and Tokyo). Reacting events get a planted two-day jump on the
    line's own day 0 (rule 8b) and a continuation of `drift` (units of sigma x sqrt 5) over days +2 to +6. The Tokyo
    fund starts late, so the index substitution of rule 8a is exercised."""
    rng = np.random.default_rng(seed)
    us_idx = pd.bdate_range("2004-01-01", "2026-10-30")
    tk_idx = us_idx[rng.random(len(us_idx)) > 0.03]
    SYN.clear()
    SYN_EARN.clear()
    mret = {}
    for ex, idx in (("US", us_idx), ("TSE", tk_idx)):
        r = rng.normal(0.0003, 0.010, len(idx))
        mret[ex] = r
        c = 100 * np.exp(np.cumsum(r))
        fund = pd.DataFrame({"close": c, "high": c * 1.004, "low": c * 0.996}, index=idx)
        SYN[BENCH[ex][0]] = fund.iloc[1500:] if ex == "TSE" else fund
        SYN[BENCH[ex][1]] = fund
    issuers = []
    for i in range(220):
        tokyo = i % 5 == 0
        issuers.append(dict(issuer=f"I{i:03d}", lines=f"TSE:{1000 + i};US:J{i:03d}" if tokyo else f"US:SYN{i:03d}",
                            cik="" if tokyo else str(100000 + i)))
    rows = []
    forums = ["scotus", "cafc", "itc_id", "itc_fd"]
    for i in range(2600):
        f = forums[i % 4]
        d = us_idx[int(rng.integers(400, len(us_idx) - 30))].date() - dt.timedelta(days=int(rng.integers(0, 2)))
        iss = issuers[int(rng.integers(0, len(issuers)))]
        tier = str(rng.choice(["direct", "A", "B1", "B2", "C"], p=[0.4, 0.1, 0.25, 0.15, 0.1]))
        rows.append(dict(forum=f, ruling=f"{f}{i}", inv=f"337-{int(rng.integers(1000, 1300))}" if f.startswith("itc") else "",
                         date=d.isoformat(), side=str(rng.choice(["p", "r"])), name=f"N{i}", tier=tier, issuer=iss["issuer"],
                         lines=iss["lines"], cik=iss["cik"], fallback_lines="", fallback_issuer="", fallback_cik="",
                         link_dated=str(bool(rng.random() > 0.05))))
        if rng.random() < 0.03:   # a second, lower tier naming another issuer: rule 5
            other = issuers[int(rng.integers(0, len(issuers)))]
            rows.append({**rows[-1], "tier": "C", "issuer": other["issuer"], "lines": other["lines"], "cik": other["cik"]})
    s = pd.DataFrame(rows)
    DATA.mkdir(parents=True, exist_ok=True)
    s.to_csv(SIDES, index=False)
    for iss in issuers:
        mine = s[s["issuer"] == iss["issuer"]]
        for k, ln in enumerate(iss["lines"].split(";")):
            code, ex = sym(ln)
            idx = tk_idx if ex == "TSE" else us_idx
            sig = float(rng.uniform(0.010, 0.025))
            e = rng.normal(0, sig, len(idx))
            if k == 0:                                   # plant on the line rule 7 selects
                for f, d in zip(mine["forum"], mine["date"]):
                    p = first_session(idx, ex, f, dt.date.fromisoformat(d))
                    if p + 8 < len(idx) and rng.random() < 0.3:
                        sgn = 1 if rng.random() < 0.5 else -1
                        e[p] += sgn * 3.5 * sig
                        e[p + 1] += sgn * 1.0 * sig
                        e[p + 2: p + 7] += sgn * drift * sig * math.sqrt(HOLD) / HOLD
            c = 100 * np.exp(np.cumsum(float(rng.uniform(0.6, 1.4)) * mret[ex] + e))
            w = np.abs(rng.normal(0.008, 0.003, len(idx)))
            SYN[code] = pd.DataFrame({"close": c, "high": c * (1 + w), "low": c * (1 - w)}, index=idx)
            if ex == "TSE":
                SYN_EARN[code] = {idx[j].date() for j in range(30, len(idx), 63)}
    for f in (NSTAR, QUOTE_CACHE):
        if f.exists():
            f.unlink()


def selftest() -> None:
    os.environ.setdefault("RULINGS_SCRATCH", str(SCRATCH / "results"))
    df = pd.DataFrame(dict(issuer=list("ABCDE"),
                           decision_date=[dt.date(2020, 1, 2)] * 2 + [dt.date(2020, 1, 3), dt.date(2020, 1, 6), dt.date(2020, 1, 8)],
                           day0=[dt.date(2020, 1, 2), dt.date(2020, 1, 3), dt.date(2020, 1, 3), dt.date(2020, 1, 6), dt.date(2020, 1, 8)],
                           rulings_all=["x:1", "x:1", "itc_id:2", "itc_fd:3", "y:9"], inv_all=["", "", "337-1", "337-1", ""]))
    lab = clusters(df)
    assert lab[0] == lab[1], "rule 14: one decision is one cluster even when day 0 differs by market"
    assert lab[2] == lab[3] and lab[0] != lab[2] and lab[4] not in (lab[0], lab[2]), "rule 14: investigation clusters"
    cal = {("ABC.US", dt.date(2020, 1, 2))}
    assert is_calibration(dict(us_codes="US:ABC", line="ABC.LSE", decision_date=dt.date(2020, 1, 2), day0=dt.date(2020, 1, 3)), cal), \
        "rule 6: a seen issuer moved to its home-market line is still calibration"
    assert cluster_bootstrap_p(np.array([1.0, 1.0, 1.0]), np.array([0, 0, 0])) == 0.0
    t = pd.DataFrame(dict(forum=["x", "x"], ruling=["1", "1"], side=["p", "p"], name=["n", "n"], tier=["C", "B1"], issuer=["Q", "R"]))
    r, n = resolve_tiers(t)
    assert len(r) == 1 and r["issuer"].iloc[0] == "R" and list(n.values()) == [1], "rule 5: highest tier wins"
    assert math.ceil(((Z_A + Z_B) * 1.0 / 0.25) ** 2) == 99, "rule 16 formula"
    cal = pd.bdate_range("2020-01-01", "2020-01-31")
    wed = dt.date(2020, 1, 8)
    assert cal[first_session(cal, "US", "scotus", wed)].date() == wed, "rule 8b: US line, same day"
    assert cal[first_session(cal, "TSE", "scotus", wed)].date() == dt.date(2020, 1, 9), "rule 8b: Asian line, next session"
    assert cal[first_session(cal, "LSE", "eu", wed)].date() == wed, "rule 8b: European line on an EU judgment, same day"
    assert cal[first_session(cal, "LSE", "cafc", wed)].date() == dt.date(2020, 1, 9), "rule 8b: European line on a US decision"
    results = {}
    for drift in (0.0, 1.0):
        synthetic(drift)
        if drift == 0.0:
            stage_nstar(power=True)
            pw = json.loads(NSTAR.with_name("power.json").read_text())
            assert pw["nstar_by_delta"]["0.3"] < pw["nstar_by_delta"]["0.25"] and not NSTAR.exists(), "power mode"
        stage_nstar()
        rec = json.loads(NSTAR.read_text())
        assert rec["nstar"] and rec["control_days"] > 100, "n* recorded on control days"
        v, ev = stage_run()
        assert (ev["exchange"] == "TSE").sum() > 0, "home-market lines selected (rule 7)"
        assert (ev["model"] == "index").sum() > 0, "index substitution exercised (rule 8a)"
        prim = ev[ev["reacting"] & (ev["sample"] == "primary") & ev["link_dated"]]
        tse = prim[prim["exchange"] == "TSE"]
        results[drift] = (v, float(np.nanmean(prim["SG"])), float(np.nanmean(prim["SN"])), float(np.nanmean(tse["SG"])))
        log(f"self-test drift {drift}: verdict {v}; mean SG {results[drift][1]:+.3f}, mean SN {results[drift][2]:+.3f} "
            f"on {len(prim)} events ({len(tse)} Tokyo, mean SG {results[drift][3]:+.3f}); n* {rec['nstar']}")
    assert abs(results[0.0][1]) < 0.15, "no planted drift: mean gross SG near zero"
    assert results[0.0][2] < results[0.0][1], "costs lower the net return"
    assert results[0.0][0] in ("KILL", "INCONCLUSIVE", "UNSCORABLE"), "null does not support"
    # same seed, same events: the planted drift (1.0) is recovered as the difference from the null run
    assert results[1.0][1] - results[0.0][1] > 0.7, "planted drift recovered in gross SG"
    assert results[1.0][3] - results[0.0][3] > 0.7, "planted drift recovered on next-session (Tokyo) lines"
    log("self-test passed; nothing written under data/ or results/")


def main() -> None:
    if SELFTEST:
        selftest()
        return
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    if stage == "nstar":
        stage_nstar()
    elif stage == "power":
        stage_nstar(power=True)
    elif stage == "dbcost":
        stage_dbcost()
    elif stage == "run":
        stage_run()
    else:
        sys.exit("usage: python scripts/moon_t.py power|dbcost|nstar|run   (RULINGS_SELFTEST=1 for the self-test)")


if __name__ == "__main__":
    main()
