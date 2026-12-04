"""Freeze the Tide source amendment and Tide v2 together (joint rule: both are fixed before any PTAB record is read).

  python scripts/tide_freeze.py --check   report what still blocks the freeze; writes nothing
  python scripts/tide_freeze.py           write prereg/tide_source_amendment.md and prereg/tide_v2_prereg.md, add both
                                          hashes to the README's Tide row, and print them

Refuses if either frozen file already exists, if either draft still holds an operator input or mapping entry
("to be entered", "To be confirmed", "TBD", "____", "[confirm"), if the amendment's KIND values in
scripts/tide_odp_convert.py are not stated in the amendment, or if data/tide/ptab_decisions.csv already exists (a
converted file would mean PTAB rows were read before the amendment was hashed).
RULINGS_SELFTEST=1 runs on copies in a scratch folder.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SELFTEST = os.environ.get("RULINGS_SELFTEST") == "1"
ROOT = Path(tempfile.mkdtemp(prefix="tide_freeze_")) if SELFTEST else REPO
OPEN = re.compile(r"to be entered|to be confirmed|\bTBD\b|____|\[confirm", re.I)
PAIRS = [("docs/drafts/tide_source_amendment_DRAFT.md", "prereg/tide_source_amendment.md", "Tide source amendment"),
         ("docs/drafts/tide_v2_prereg_DRAFT.md", "prereg/tide_v2_prereg.md", "Tide v2")]


def kind_values() -> list[str]:
    src = (ROOT / "scripts" / "tide_odp_convert.py").read_text()
    m = re.search(r"KIND = \{(.*?)\}", src, re.S)
    return re.findall(r'"([^"]+)":\s*"(?:fwd|institution)"', m.group(1)) if m else []


def problems() -> list[str]:
    out = []
    for draft, frozen, label in PAIRS:
        d, f = ROOT / draft, ROOT / frozen
        if f.exists():
            out.append(f"{frozen} already exists: frozen specifications are never rewritten")
        if not d.exists():
            out.append(f"{draft} is missing")
            continue
        for i, line in enumerate(d.read_text().splitlines(), 1):
            if OPEN.search(line):
                out.append(f"{label}, line {i}: open entry: {line.strip()[:110]}")
    amend = (ROOT / PAIRS[0][0]).read_text().lower() if (ROOT / PAIRS[0][0]).exists() else ""
    for v in kind_values():
        if v.lower() not in amend:
            out.append(f"decision-type value '{v}' (KIND in scripts/tide_odp_convert.py) is not stated in the amendment")
    if (ROOT / "data" / "tide" / "ptab_decisions.csv").exists():
        out.append("data/tide/ptab_decisions.csv exists: PTAB rows were converted before the amendment was hashed")
    return out


def freeze() -> list[tuple[str, str]]:
    done = []
    for draft, frozen, label in PAIRS:
        text = (ROOT / draft).read_text()
        text = re.sub(r"^# DRAFT, not frozen: ", "# ", text, count=1)
        text = re.sub(r"(?m)^Status: draft.*$", "Status: frozen. Not to be edited; results are appended elsewhere.", text, count=1)
        f = ROOT / frozen
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        done.append((label, hashlib.sha256(f.read_bytes()).hexdigest()))
    readme = ROOT / "README.md"
    if readme.exists():
        lines = readme.read_text().split("\n")
        for i, line in enumerate(lines):
            if "Tide" in line and "tide_prereg.md" in line and line.rstrip().endswith("|"):
                add = " ".join(f"{lab} frozen, SHA-256 `{h}`." for lab, h in done)
                lines[i] = line.rstrip()[:-1].rstrip() + f" {add} |"
                break
        readme.write_text("\n".join(lines))
    return done


def selftest() -> None:
    for rel in [p for pair in PAIRS for p in pair[:1]] + ["scripts/tide_odp_convert.py", "README.md"]:
        (ROOT / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, ROOT / rel)
    assert any("open entry" in p for p in problems()), "the mapping table is still open in the draft"
    a = ROOT / PAIRS[0][0]
    a.write_text(OPEN.sub("decisionData.decisionTypeCategory", a.read_text())
                 + "\nValues: " + ", ".join(kind_values()) + "\n")
    v2 = ROOT / PAIRS[1][0]
    v2.write_text(OPEN.sub("set", v2.read_text()))
    assert problems() == [], problems()
    done = freeze()
    assert len(done) == 2 and all(len(h) == 64 for _, h in done)
    assert (ROOT / "prereg/tide_v2_prereg.md").read_text().startswith("# Project Tide v2")
    assert any("already exists" in p for p in problems()), "a second freeze is refused"
    print("tide_freeze self-test passed")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if SELFTEST:
        selftest()
        sys.exit(0)
    p = problems()
    if p or a.check:
        print("\n".join(p) if p else "ready to freeze")
        sys.exit(1 if p else 0)
    for label, h in freeze():
        print(f"{label}: SHA-256 {h}")
