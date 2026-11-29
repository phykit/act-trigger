import datetime as dt
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "watchdog"))
import app  # noqa: E402

UTC = dt.timezone.utc


def t(s):
    return dt.datetime.fromisoformat(s).replace(tzinfo=UTC)


class Slot(unittest.TestCase):
    def test_weekday_after_slot(self):
        self.assertEqual(app.latest_slot(t("2026-11-26T23:00")), t("2026-11-26T22:37"))

    def test_weekday_before_slot(self):
        self.assertEqual(app.latest_slot(t("2026-11-26T10:00")), t("2026-11-25T22:37"))

    def test_weekend_points_to_friday(self):
        self.assertEqual(app.latest_slot(t("2026-11-29T12:00")), t("2026-11-27T22:37"))

    def test_monday_morning_points_to_friday(self):
        self.assertEqual(app.latest_slot(t("2026-11-30T09:00")), t("2026-11-27T22:37"))


def run(created, conclusion="success", status="completed"):
    return {"created_at": created, "conclusion": conclusion, "status": status, "html_url": "u"}


class Runs(unittest.TestCase):
    slot = t("2026-11-27T22:37")

    def test_late_but_successful_run_is_fine(self):
        self.assertEqual(app.check_runs([run("2026-11-28T04:09:31Z")], self.slot, t("2026-11-28T12:00")), [])

    def test_missing_run_within_grace_is_quiet(self):
        self.assertEqual(app.check_runs([run("2026-11-27T04:00:00Z")], self.slot, t("2026-11-28T08:00")), [])

    def test_missing_run_after_grace_alerts(self):
        out = app.check_runs([run("2026-11-27T04:00:00Z")], self.slot, t("2026-11-28T11:00"))
        self.assertEqual(out[0][0], "run_missed:2026-11-27")

    def test_failed_run_alerts(self):
        out = app.check_runs([run("2026-11-28T04:00:00Z", "failure")], self.slot, t("2026-11-28T05:00"))
        self.assertEqual(out[0][0], "run_failed:2026-11-27")

    def test_failure_then_manual_success_is_fine(self):
        runs = [run("2026-11-28T09:00:00Z"), run("2026-11-28T04:00:00Z", "failure")]
        self.assertEqual(app.check_runs(runs, self.slot, t("2026-11-28T10:00")), [])

    def test_in_progress_is_quiet(self):
        out = app.check_runs([run("2026-11-28T04:00:00Z", None, "in_progress")], self.slot, t("2026-11-28T04:10"))
        self.assertEqual(out, [])


class Commits(unittest.TestCase):
    slot = t("2026-11-27T22:37")

    def test_no_commit_after_grace(self):
        self.assertEqual(app.check_commits([], self.slot, t("2026-11-28T11:00"))[0][0], "commit_stale:2026-11-27")

    def test_commit_present(self):
        c = [{"commit": {"committer": {"date": "2026-11-28T04:09:52Z"}}}]
        self.assertEqual(app.check_commits(c, self.slot, t("2026-11-28T11:00")), [])


class Logs(unittest.TestCase):
    def test_clean_summary_line(self):
        self.assertEqual(app.check_log("capture_x.log", "events: 1; minute captured 1; daily captured 0\n"), [])

    def test_failure_lines(self):
        text = ("minute bars failed VFC: No data found\n"
                "Federal Circuit detection failed this run, retried next run: CourtListener 429\n"
                "events: 1; minute captured 0; daily captured 0\n")
        out = app.check_log("capture_x.log", text)
        self.assertEqual(out[0][0], "log_errors:capture_x.log")
        self.assertIn("2 failure line(s)", out[0][1])

    def test_events_missed_note(self):
        csv_text = "event_id,note\nFC-1-A,\nFC-2-B,minute capture missed (more than seven days after decision)\n"
        self.assertEqual([k for k, _ in app.check_events(csv_text)], ["capture_missed:FC-2-B"])


if __name__ == "__main__":
    unittest.main()
