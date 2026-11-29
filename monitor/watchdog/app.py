"""Court-monitor watchdog: checks that Project Air's daily capture ran and captured cleanly.

Runs hourly in AWS Lambda. It reads phykit/act-trigger through the GitHub API only; it never
writes to the repository and never touches a frozen specification.

Checks
  workflow_disabled   the air workflow is no longer active (for example, disabled for inactivity)
  run_missed          no air run started for the latest scheduled slot, after the grace period
  run_failed          the latest air run for the slot finished with a conclusion other than success
  commit_stale        no commit under data/air since the latest slot, after the grace period
  log_errors          the latest capture log contains a failure line (the script catches its own
                      errors, so a run can report success while a capture failed)
  capture_missed      an event in data/air/events.csv carries a "missed" note
  github_unreachable  the GitHub API could not be read (includes an expired token)

Each alert is sent once (deduplicated by key in an SSM parameter). A weekly heartbeat reports the
current status so that silence can be trusted. Event {"test": true} sends a test alert.
"""
from __future__ import annotations

import base64
import csv
import datetime as dt
import io
import json
import os
import urllib.error
import urllib.request

REPO = os.environ.get("REPO", "phykit/act-trigger")
WORKFLOW = os.environ.get("WORKFLOW_FILE", "air.yml")
SLOT_HOUR, SLOT_MINUTE = 22, 37          # air.yml cron "37 22 * * 1-5" (UTC)
SLOT_WEEKDAYS = {0, 1, 2, 3, 4}          # Monday to Friday
GRACE_HOURS = float(os.environ.get("GRACE_HOURS", "12"))  # GitHub has started runs up to ~7.5 h late
LOG_FAILURE_MARKERS = ("failed", "throttled", "missed", "traceback", "error")
STATE_PARAM = os.environ.get("STATE_PARAM", "/court-monitor/watchdog-state")
TOKEN_PARAM = os.environ.get("TOKEN_PARAM", "/court-monitor/github-token")
TOPIC_ARN = os.environ.get("TOPIC_ARN", "")
DRY_RUN = os.environ.get("DRY_RUN") == "1"
STATE_KEEP_DAYS = 21


# ---------------------------------------------------------------- time logic

def latest_slot(now: dt.datetime) -> dt.datetime:
    """Most recent scheduled air slot at or before now (UTC)."""
    day = now.replace(hour=SLOT_HOUR, minute=SLOT_MINUTE, second=0, microsecond=0)
    if day > now:
        day -= dt.timedelta(days=1)
    while day.weekday() not in SLOT_WEEKDAYS:
        day -= dt.timedelta(days=1)
    return day


def parse_ts(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


# ---------------------------------------------------------------- pure checks

def check_runs(runs: list[dict], slot: dt.datetime, now: dt.datetime) -> list[tuple[str, str]]:
    """runs: GitHub workflow runs (newest first). Returns (key, message) alerts."""
    since = slot - dt.timedelta(hours=1)
    for_slot = [r for r in runs if parse_ts(r["created_at"]) >= since]
    overdue = now - slot > dt.timedelta(hours=GRACE_HOURS)
    tag = slot.strftime("%Y-%m-%d")
    if not for_slot:
        if overdue:
            return [(f"run_missed:{tag}",
                     f"Air did not run for the {slot:%a %d %b %H:%M} UTC slot "
                     f"({GRACE_HOURS:.0f} h grace has passed). One-minute bars are only "
                     f"available for seven days: start the air workflow by hand.")]
        return []
    if any(r.get("conclusion") == "success" for r in for_slot):
        return []
    done = [r for r in for_slot if r.get("status") == "completed"]
    if done:
        r = done[0]
        return [(f"run_failed:{tag}",
                 f"Air run for the {slot:%a %d %b} slot finished '{r.get('conclusion')}'. "
                 f"Run: {r.get('html_url', '')}")]
    return []


def check_commits(commits: list[dict], slot: dt.datetime, now: dt.datetime) -> list[tuple[str, str]]:
    if now - slot <= dt.timedelta(hours=GRACE_HOURS):
        return []
    since = slot - dt.timedelta(hours=1)
    if any(parse_ts(c["commit"]["committer"]["date"]) >= since for c in commits):
        return []
    return [(f"commit_stale:{slot:%Y-%m-%d}",
             f"No commit under data/air since the {slot:%a %d %b} slot: the run may have "
             f"captured but failed to push.")]


def check_log(name: str, text: str) -> list[tuple[str, str]]:
    bad = [ln.strip() for ln in text.splitlines()
           if any(m in ln.lower() for m in LOG_FAILURE_MARKERS)]
    if not bad:
        return []
    shown = "\n  ".join(bad[:10])
    return [(f"log_errors:{name}", f"{name} contains {len(bad)} failure line(s):\n  {shown}")]


def check_events(csv_text: str) -> list[tuple[str, str]]:
    out = []
    for row in csv.DictReader(io.StringIO(csv_text)):
        note = (row.get("note") or "").strip()
        if "missed" in note.lower():
            eid = row.get("event_id", "?")
            out.append((f"capture_missed:{eid}", f"Event {eid}: {note}"))
    return out


# ---------------------------------------------------------------- GitHub access

class GitHubError(Exception):
    pass


def _token() -> str | None:
    if os.environ.get("GITHUB_TOKEN"):
        return os.environ["GITHUB_TOKEN"]
    if DRY_RUN:
        return None
    import boto3
    try:
        p = boto3.client("ssm").get_parameter(Name=TOKEN_PARAM, WithDecryption=True)
        return p["Parameter"]["Value"].strip()
    except Exception:  # parameter missing: fall back to unauthenticated reads (public repo)
        return None


def gh(path: str, token: str | None):
    req = urllib.request.Request(f"https://api.github.com/{path}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "court-monitor-watchdog")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        hint = " (token expired or lacks read access?)" if e.code in (401, 403) else ""
        raise GitHubError(f"GitHub {e.code} on {path}{hint}") from e
    except urllib.error.URLError as e:
        raise GitHubError(f"GitHub unreachable on {path}: {e.reason}") from e


def gh_file(path: str, token: str | None) -> str:
    d = gh(f"repos/{REPO}/contents/{path}", token)
    if d.get("encoding") == "base64" and d.get("content"):
        return base64.b64decode(d["content"]).decode("utf-8", "replace")
    if d.get("download_url"):  # files over 1 MB come without inline content
        req = urllib.request.Request(d["download_url"], headers={"User-Agent": "court-monitor-watchdog"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", "replace")
    return ""


def run_checks(now: dt.datetime, token: str | None) -> tuple[list[tuple[str, str]], list[str]]:
    """Returns (alerts, status lines)."""
    slot = latest_slot(now)
    alerts: list[tuple[str, str]] = []
    status = [f"Latest air slot: {slot:%a %d %b %Y %H:%M} UTC"]

    wf = gh(f"repos/{REPO}/actions/workflows/{WORKFLOW}", token)
    if wf.get("state") != "active":
        alerts.append((f"workflow_disabled:{now:%Y-%m-%d}",
                       f"The air workflow state is '{wf.get('state')}'. Re-enable it under "
                       f"Actions > air in phykit/act-trigger."))
    status.append(f"Workflow state: {wf.get('state')}")

    runs = gh(f"repos/{REPO}/actions/workflows/{WORKFLOW}/runs?per_page=10", token)["workflow_runs"]
    alerts += check_runs(runs, slot, now)
    if runs:
        r = runs[0]
        status.append(f"Latest run: {r['created_at']} {r.get('status')}/{r.get('conclusion')}")

    since = (slot - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    commits = gh(f"repos/{REPO}/commits?path=data/air&since={since}&per_page=5", token)
    alerts += check_commits(commits, slot, now)
    status.append(f"data/air commits since slot: {len(commits)}")

    logs = [f for f in gh(f"repos/{REPO}/contents/data/air/logs", token)
            if f["name"].startswith("capture_") and f["name"].endswith(".log")]
    if logs:
        latest = max(logs, key=lambda f: f["name"])
        text = gh_file(latest["path"], token)
        alerts += check_log(latest["name"], text)
        status.append(f"Latest log {latest['name']}: {text.strip().splitlines()[-1] if text.strip() else '(empty)'}")

    alerts += check_events(gh_file("data/air/events.csv", token))
    return alerts, status


# ---------------------------------------------------------------- state and alerting

def load_state() -> dict:
    if DRY_RUN:
        try:
            with open(os.environ.get("STATE_FILE", "/tmp/watchdog_state.json")) as f:
                return json.load(f)
        except FileNotFoundError:
            return {}
    import boto3
    try:
        v = boto3.client("ssm").get_parameter(Name=STATE_PARAM)["Parameter"]["Value"]
        return json.loads(v)
    except Exception:
        return {}


def save_state(state: dict, now: dt.datetime) -> None:
    cutoff = (now - dt.timedelta(days=STATE_KEEP_DAYS)).isoformat()
    state = {k: v for k, v in state.items() if v >= cutoff}
    body = json.dumps(state, separators=(",", ":"))
    if DRY_RUN:
        with open(os.environ.get("STATE_FILE", "/tmp/watchdog_state.json"), "w") as f:
            f.write(body)
        return
    import boto3
    boto3.client("ssm").put_parameter(Name=STATE_PARAM, Value=body, Type="String", Overwrite=True)


def publish(subject: str, message: str) -> None:
    if DRY_RUN or not TOPIC_ARN:
        print(f"--- {subject}\n{message}\n")
        return
    import boto3
    boto3.client("sns").publish(TopicArn=TOPIC_ARN, Subject=subject[:99], Message=message)


def handler(event=None, context=None):
    event = event or {}
    now = dt.datetime.now(dt.timezone.utc)
    if event.get("now"):  # for tests only
        now = parse_ts(event["now"])

    if event.get("test"):
        publish("[court-monitor] Test alert",
                f"Test alert sent {now:%Y-%m-%d %H:%M} UTC. If you can read this, alerts reach you.")
        return {"sent": "test"}

    try:
        alerts, status = run_checks(now, _token())
    except GitHubError as e:
        alerts, status = [(f"github_unreachable:{now:%Y-%m-%d}", str(e))], [str(e)]

    state = load_state()
    fresh = [(k, m) for k, m in alerts if k not in state]
    for k, _ in fresh:
        state[k] = now.isoformat()
    if fresh:
        publish(f"[court-monitor] {len(fresh)} Air problem(s)",
                "\n\n".join(m for _, m in fresh) + "\n\nStatus:\n  " + "\n  ".join(status))
    if event.get("heartbeat"):
        head = "All checks passing." if not alerts else f"{len(alerts)} open issue(s), already alerted."
        publish("[court-monitor] Weekly heartbeat", head + "\n\nStatus:\n  " + "\n  ".join(status))
    save_state(state, now)
    return {"alerts": [k for k, _ in alerts], "new": [k for k, _ in fresh], "status": status}
