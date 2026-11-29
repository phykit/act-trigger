"""Freezes the Moon-T draft into prereg/moon_t_prereg.md and records its SHA-256, as the repository's other
specifications are recorded (README table row; INVESTIGATION status). Refuses unless every precondition the draft
states is met. It never overwrites a frozen specification.

  python scripts/moon_t_freeze.py --check     report the preconditions only; writes nothing
  python scripts/moon_t_freeze.py             freeze (after a clean --check)
  python scripts/moon_t_freeze.py --without-ptab
                                              freeze with no PTAB rows; only on an explicit operator decision, since
                                              rule 2 says the USPTO key is required before freezing

Preconditions:
  1. prereg/moon_t_prereg.md does not exist.
  2. No operator input is left open: no "To be confirmed", "____", "TBD" or "[confirm" anywhere in the draft.
  3. data/moon_t/sides.csv exists and contains PTAB rows (or --without-ptab).
  4. data/moon_t/power.json exists, was computed on the current sides.csv, and every market with events has a
     benchmark series (the n* stage would otherwise stop after the freeze).
The frozen file is the draft with its title and status paragraph replaced by a freeze statement (date, source
commit); the rest is byte for byte the draft.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRAFT = ROOT / "docs" / "drafts" / "moon_t_prereg_DRAFT.md"
SPEC = ROOT / "prereg" / "moon_t_prereg.md"
SIDES = ROOT / "data" / "moon_t" / "sides.csv"
POWER = ROOT / "data" / "moon_t" / "power.json"
README = ROOT / "README.md"
OPEN_MARKERS = ("To be confirmed", "____", "TBD", "[confirm")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def checks(without_ptab: bool) -> list[str]:
    fails = []
    if SPEC.exists():
        fails.append(f"{SPEC.relative_to(ROOT)} already exists: a frozen specification is never overwritten")
    text = DRAFT.read_text()
    for m in OPEN_MARKERS:
        for n, line in enumerate(text.splitlines(), 1):
            if m in line:
                fails.append(f"draft line {n} is still open ({m!r}): {line.strip()[:100]}")
    if not SIDES.exists():
        fails.append("data/moon_t/sides.csv is missing: run scripts/moon_t_sides.py")
    else:
        forums = {ln.split(",", 1)[0] for ln in SIDES.read_text().splitlines()[1:]}
        if "ptab" not in forums and not without_ptab:
            fails.append("sides.csv has no PTAB rows; rule 2 requires them (or freeze with --without-ptab on an operator decision)")
    if not POWER.exists():
        fails.append("data/moon_t/power.json is missing: run the power analysis on the current sides")
    else:
        p = json.loads(POWER.read_text())
        if p.get("markets_without_benchmark"):
            fails.append(f"markets without a benchmark series: {p['markets_without_benchmark']}")
        if SIDES.exists() and POWER.stat().st_mtime < SIDES.stat().st_mtime and "GITHUB_ACTIONS" not in os.environ:
            fails.append("power.json is older than sides.csv: rerun the power analysis")
    return fails


def freeze(without_ptab: bool) -> None:
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    today = dt.date.today()
    text = DRAFT.read_text()
    lines = text.splitlines(keepends=True)
    assert lines[0].startswith("# DRAFT, not frozen: "), "unexpected draft title"
    title = "# Pre-registration: " + lines[0][len("# DRAFT, not frozen: "):]
    status_i = next(i for i, ln in enumerate(lines) if ln.startswith("Status: "))
    status = (f"Status: frozen {today.isoformat()} from `docs/drafts/moon_t_prereg_DRAFT.md` at commit {commit}"
              + (" without PTAB rows (operator decision)" if without_ptab else "")
              + ". This file is never edited; any change is a new, separately hashed specification.\n")
    out = [title] + lines[1:status_i] + [status] + lines[status_i + 1:]
    SPEC.parent.mkdir(parents=True, exist_ok=True)
    SPEC.write_text("".join(out))
    h = sha(SPEC)
    forums = "Supreme Court, Federal Circuit, " + ("" if without_ptab else "PTAB, ") + "ITC Section 337 and EU judgments"
    row = (f"| Moon-T: the parent channel, tested as a trade net of costs ({forums}; parent-resolved and direct "
           f"parties; home-market lines) | Frozen "
           f"{today.day} {today:%B %Y}: `prereg/moon_t_prereg.md`, SHA-256 `{h}`. Not run |\n")
    r = README.read_text().splitlines(keepends=True)
    at = next((i for i, ln in enumerate(r) if ln.startswith("| Moon: ")), None)
    if at is None:
        sys.exit("README has no Moon row to place the Moon-T row after; add it by hand")
    r.insert(at + 1, row)
    README.write_text("".join(r))
    print(f"frozen {SPEC.relative_to(ROOT)} SHA-256 {h}; README row added. Commit both, then run the nstar stage once.")


def main() -> None:
    without_ptab = "--without-ptab" in sys.argv
    fails = checks(without_ptab)
    for f in fails:
        print("NOT READY:", f)
    if "--check" in sys.argv:
        print("ready to freeze" if not fails else f"{len(fails)} precondition(s) unmet")
        return
    if fails:
        sys.exit("freeze refused")
    freeze(without_ptab)


if __name__ == "__main__":
    main()
