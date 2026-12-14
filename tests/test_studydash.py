"""Tests for the studydash collector's pure logic.

Run from the repo root:  python3 -m unittest discover -s tests
The script has no .py suffix, so it is loaded by path. Nothing here touches
~/.local/state or ~/.config: every test passes data in, or uses a temp dir.
"""

import contextlib
import importlib.machinery
import io
import importlib.util
import os
import tempfile
import unittest
from unittest import mock
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "studydash")

# A target date that is always in the future: setup refuses past dates, so a
# hardcoded year would make these tests fail once it arrives.
FUTURE = date.today() + timedelta(days=365)
LATER = FUTURE + timedelta(days=150)


def load():
    loader = importlib.machinery.SourceFileLoader("studydash", SCRIPT)
    spec = importlib.util.spec_from_loader("studydash", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def session(start, end):
    return {"start": start, "end": end}


class Base(unittest.TestCase):
    def setUp(self):
        # A fresh module per test, so apply_config() in one test cannot leak
        # settings into the next.
        self.m = load()
        self.m.TARGET_DATE = date(2026, 12, 15)
        self.m.COURSE_NAME = "Test course"


class Course(Base):
    def test_unknown_with_a_single_point(self):
        out = self.m.build_course([{"date": "2026-11-20", "percent": 50}], date(2026, 11, 25))
        self.assertEqual(out["status"], "unknown")
        self.assertIsNone(out["percent_per_week_actual"])

    def test_behind_when_actual_is_under_required(self):
        # 5%/wk actual; 30% left over 3 weeks needs 10%/wk.
        rows = [{"date": "2026-11-10", "percent": 60}, {"date": "2026-11-24", "percent": 70}]
        out = self.m.build_course(rows, date(2026, 11, 24))
        self.assertEqual(out["percent_per_week_actual"], 5.0)
        self.assertEqual(out["status"], "behind")

    def test_past_deadline_with_recent_progress_is_behind(self):
        rows = [{"date": "2026-12-10", "percent": 80}, {"date": "2026-12-19", "percent": 95}]
        out = self.m.build_course(rows, date(2026, 12, 20))
        self.assertEqual(out["status"], "behind")
        self.assertEqual(out["days_remaining"], -5)
        self.assertIsNone(out["percent_per_week_required"])

    def test_finished_is_done_even_past_deadline(self):
        rows = [{"date": "2026-12-10", "percent": 100}]
        out = self.m.build_course(rows, date(2026, 12, 20))
        self.assertEqual(out["status"], "done")
        self.assertIsNone(out["percent_per_week_required"])

    def test_new_course_ignores_everything_before_the_marker(self):
        rows = [{"date": "2026-11-20", "percent": 90},
                {"date": "2026-12-12", "percent": 100},
                {"date": "2026-12-14", "course_start": "Test course"},
                {"date": "2026-12-14", "percent": 2},
                {"date": "2026-12-21", "percent": 6}]
        self.m.TARGET_DATE = date(2027, 12, 1)
        out = self.m.build_course(rows, date(2026, 12, 21))
        self.assertEqual(out["percent"], 6)
        # Against the old 100% this was around -20%/wk and "behind".
        self.assertEqual(out["percent_per_week_actual"], 4.0)
        self.assertEqual(out["status"], "ahead")

    def test_fresh_course_has_no_progress(self):
        rows = [{"date": "2026-12-12", "percent": 100},
                {"date": "2026-12-14", "course_start": "Test course"}]
        out = self.m.build_course(rows, date(2026, 12, 14))
        self.assertEqual(out["percent"], 0)
        self.assertEqual(out["status"], "unknown")

    def test_stale_progress_is_behind(self):
        rows = [{"date": "2026-10-01", "percent": 40}, {"date": "2026-11-01", "percent": 90}]
        self.assertEqual(self.m.build_course(rows, date(2026, 11, 20))["status"], "behind")

    def test_pace_window_anchors_on_value_when_it_opened(self):
        # 50% held from 10-01; inside the window only one point. The baseline
        # is 50% at the window's opening day, so the gap counts against pace.
        ref = date(2026, 11, 28)
        rows = [{"date": "2026-10-01", "percent": 50}, {"date": "2026-11-28", "percent": 58}]
        out = self.m.build_course(rows, ref)
        self.assertEqual(out["percent_per_week_actual"], 2.0)   # 8% over 4 weeks


class Hours(Base):
    def test_sub_minute_sessions_are_ignored(self):
        rows = [session("2026-11-24T10:00:00+01:00", "2026-11-24T10:00:30+01:00"),
                session("2026-11-24T11:00:00+01:00", "2026-11-24T12:00:00+01:00")]
        out, _ = self.m.build_hours(rows, date(2026, 11, 25))
        self.assertEqual(out["weeks"][-1]["hours"], 1.0)

    def test_long_session_is_capped_and_reported(self):
        rows = [session("2026-11-24T00:00:00+01:00", "2026-11-24T10:00:00+01:00")]
        out, truncated = self.m.build_hours(rows, date(2026, 11, 25))
        self.assertEqual(out["weeks"][-1]["hours"], 4.0)
        self.assertEqual(out["truncated_count"], 1)
        self.assertEqual(truncated[0]["real_hours"], 10.0)


class Revision(Base):
    def test_first_review_is_due_after_completion(self):
        rows = [{"room": "A", "completed": "2026-11-01", "reviews": []}]
        due = self.m.build_revision(rows, date(2026, 11, 10))["due"]
        self.assertEqual(due, [{"room": "A", "interval": "7d", "stage": 1, "stages": 3,
                                "overdue_days": 2, "cold": False}])

    def test_late_review_pushes_the_next_one_out(self):
        # The 7d review was done 50 days late; the 30d one runs from it.
        rows = [{"room": "A", "completed": "2026-09-01", "reviews": ["2026-10-28"]}]
        self.assertEqual(self.m.build_revision(rows, date(2026, 11, 25))["due"], [])
        due = self.m.build_revision(rows, date(2026, 11, 30))["due"]
        self.assertEqual(due, [{"room": "A", "interval": "30d", "stage": 2, "stages": 3,
                                "overdue_days": 3, "cold": False}])

    def test_due_topics_are_not_also_cold(self):
        rows = [{"room": "A", "completed": "2026-06-01", "reviews": []}]
        out = self.m.build_revision(rows, date(2026, 12, 1))
        self.assertEqual(len(out["due"]), 1)
        self.assertEqual(out["cold_topics"], [])

    def test_due_item_untouched_past_cold_days_is_flagged(self):
        rows = [{"room": "Old", "completed": "2026-06-01", "reviews": []},
                {"room": "New", "completed": "2026-11-01", "reviews": []}]
        out = self.m.build_revision(rows, date(2026, 12, 1))
        flags = {d["room"]: d["cold"] for d in out["due"]}
        self.assertEqual(flags, {"Old": True, "New": False})
        self.assertEqual(out["cold_due_count"], 1)
        self.assertEqual(out["cold_topics"], [])

    def test_finished_and_idle_is_cold_not_cold_due(self):
        rows = [{"room": "Z", "completed": "2026-01-01",
                 "reviews": ["2026-01-08", "2026-02-07", "2026-05-08"]},
                {"room": "D", "completed": "2026-06-01", "reviews": []}]
        out = self.m.build_revision(rows, date(2026, 12, 1))
        self.assertEqual(out["cold_topics"], ["Z"])
        self.assertEqual(out["cold_due_count"], 1)
        self.assertEqual({d["room"] for d in out["due"]} & set(out["cold_topics"]), set())

    def test_cold_is_longest_untouched_first(self):
        # All three reviews done, so nothing is due; only idleness remains.
        rows = [{"room": "Z", "completed": "2026-01-01",
                 "reviews": ["2026-01-08", "2026-02-07", "2026-05-08"]},
                {"room": "A", "completed": "2026-01-01",
                 "reviews": ["2026-01-08", "2026-02-07", "2026-06-08"]}]
        out = self.m.build_revision(rows, date(2026, 12, 1))
        self.assertEqual(out["due"], [])
        self.assertEqual(out["cold_topics"], ["Z", "A"])
        self.assertEqual(out["cold_count"], 2)

    def test_reviews_union_across_lines(self):
        rows = [{"room": "A", "completed": "2026-09-01", "reviews": []},
                {"room": "A", "completed": "2026-09-01", "reviews": ["2026-09-08"]}]
        self.assertEqual(self.m.fold_rooms(rows)["A"]["reviews"], [date(2026, 9, 8)])

    def test_resolve_room(self):
        folded = self.m.fold_rooms([{"room": n, "completed": "2026-09-01"} for n in
                                    ("Wireshark: The Basics", "Windows 1", "Windows 2")])
        self.assertEqual(self.m.resolve_room("wire", folded), "Wireshark: The Basics")
        self.assertEqual(self.m.resolve_room("Windows 2", folded), "Windows 2")
        self.assertIsNone(self.m.resolve_room("windows", folded))   # ambiguous
        self.assertIsNone(self.m.resolve_room("nope", folded))


def local(y, mo, d, h=0, mi=0):
    """An ISO timestamp in this machine's zone, like the CLI writes."""
    return datetime(y, mo, d, h, mi).astimezone().isoformat()


def hours_on(day, hours, start_hour=10):
    """A session of `hours` starting at start_hour on `day` (a date)."""
    start = datetime(day.year, day.month, day.day, start_hour).astimezone()
    return {"start": start.isoformat(), "end": (start + timedelta(hours=hours)).isoformat()}


# Wednesday; this week starts Monday 2026-12-14.
REF = date(2026, 12, 16)
WEEK = [date(2026, 12, 14) - timedelta(days=7 * i) for i in range(8)]  # WEEK[0] is this week


class History(Base):
    def history(self, sessions, progress=(), ref=REF):
        return self.m.build_history(list(sessions), list(progress), ref)

    def by_week(self, out):
        return {w["week_start"]: w for w in out["weeks"]}

    def test_shared_helper_applies_min_and_cap(self):
        rows = [hours_on(WEEK[1], 30 / 3600.0),  # 30 seconds
                hours_on(WEEK[1], 6),             # capped
                hours_on(WEEK[1], 1.5)]
        counted = self.m.counted_sessions(rows)
        self.assertEqual([round(c[2], 2) for c in counted], [4.0, 1.5])
        self.assertEqual([round(c[3], 2) for c in counted], [6.0, 1.5])

    def test_card_and_history_agree_on_the_last_four_weeks(self):
        rows = [hours_on(WEEK[6], 2), hours_on(WEEK[3], 6), hours_on(WEEK[3], 30 / 3600.0),
                hours_on(WEEK[2], 1.25), hours_on(WEEK[1], 3), hours_on(WEEK[0], 0.5)]
        card, _ = self.m.build_hours(rows, REF)
        hist = self.history(rows)
        self.assertEqual(card["weeks"],
                         [{"week_start": w["week_start"], "hours": w["hours"]}
                          for w in hist["weeks"][-4:]])
        self.assertEqual(hist["weeks"][-4]["hours"], 4.0)

    def test_empty_weeks_are_zero_not_skipped(self):
        out = self.history([hours_on(WEEK[3], 2), hours_on(WEEK[1], 2)])
        self.assertEqual([w["hours"] for w in out["weeks"]], [2.0, 0.0, 2.0, 0.0])
        self.assertEqual(out["weeks"][0]["week_start"], WEEK[3].isoformat())

    def test_only_the_current_week_is_partial(self):
        out = self.history([hours_on(WEEK[2], 1)])
        self.assertEqual([w["partial"] for w in out["weeks"]], [False, False, True])

    def test_best_and_worst_skip_the_partial_week(self):
        rows = [hours_on(WEEK[4], 3), hours_on(WEEK[2], 3), hours_on(WEEK[1], 2),
                hours_on(WEEK[0], 9)]  # WEEK[3] is empty
        out = self.history(rows)
        self.assertEqual(out["best_week"], {"week_start": WEEK[2].isoformat(), "hours": 3.0})
        self.assertEqual(out["worst_week"], {"week_start": WEEK[3].isoformat(), "hours": 0.0})

    def test_worst_tie_goes_to_the_most_recent(self):
        out = self.history([hours_on(WEEK[4], 3), hours_on(WEEK[1], 3)])
        self.assertEqual(out["worst_week"]["week_start"], WEEK[2].isoformat())

    def test_on_target_counts_full_weeks_against_current_target(self):
        rows = [hours_on(WEEK[3], 4), hours_on(WEEK[3], 1),   # 5.0: on
                hours_on(WEEK[2], 4.9),                        # under
                hours_on(WEEK[1], 4), hours_on(WEEK[1], 2),   # 6.0: on
                hours_on(WEEK[0], 4), hours_on(WEEK[0], 4)]   # partial, not counted
        out = self.history(rows)
        self.assertEqual(out["weeks_on_target"], {"hit": 2, "of": 3})
        self.m.TARGET_WEEKLY_HOURS = 6.0
        self.assertEqual(self.history(rows)["weeks_on_target"], {"hit": 1, "of": 3})

    def test_no_marker_is_all_the_current_course(self):
        out = self.history([hours_on(WEEK[2], 2), hours_on(WEEK[0], 1)])
        self.assertEqual(out["courses"], [{"name": "Test course", "start": WEEK[2].isoformat(),
                                           "end": REF.isoformat(), "hours": 3.0, "weeks": 3}])

    def test_marker_splits_by_session_start_time(self):
        marker = {"date": "2026-12-14", "at": local(2026, 12, 14, 12),
                  "course_start": "Test course", "previous": "Old course"}
        rows = [hours_on(WEEK[1], 2), hours_on(WEEK[0], 1, start_hour=9),
                hours_on(WEEK[0], 1.5, start_hour=13)]
        out = self.history(rows, [{"date": "2026-12-01", "percent": 100}, marker])
        self.assertEqual([(c["name"], c["hours"]) for c in out["courses"]],
                         [("Old course", 3.0), ("Test course", 1.5)])
        self.assertEqual(out["courses"][0]["end"], "2026-12-14")
        self.assertEqual(out["courses"][1]["start"], "2026-12-14")
        self.assertEqual(self.by_week(out)[WEEK[0].isoformat()]["course_start"], "Test course")

    def test_old_marker_without_previous_or_at(self):
        marker = {"date": "2026-12-14", "course_start": "Test course"}
        boundary = self.m.marker_time(marker)
        self.assertIsNotNone(boundary.tzinfo)
        self.assertEqual(boundary, datetime(2026, 12, 14).astimezone())
        rows = [{"start": local(2026, 12, 13, 23, 59), "end": local(2026, 12, 14, 0, 30)},
                {"start": local(2026, 12, 14, 0, 1), "end": local(2026, 12, 14, 1, 1)}]
        out = self.history(rows, [marker])
        self.assertEqual([(c["name"], c["hours"]) for c in out["courses"]],
                         [("earlier course", 0.5), ("Test course", 1.0)])
        self.assertEqual(out["courses"][0]["end"], "2026-12-13")

    def test_two_markers_make_three_courses(self):
        progress = [{"date": "2026-11-30", "at": local(2026, 11, 30, 8),
                     "course_start": "B", "previous": "A"},
                    {"date": "2026-12-14", "at": local(2026, 12, 14, 8),
                     "course_start": "C", "previous": "B renamed"}]
        rows = [hours_on(WEEK[3], 1), hours_on(WEEK[1], 2), hours_on(WEEK[0], 4)]
        out = self.history(rows, progress)
        # B is named as it was when it ended; the current one by the config.
        self.assertEqual([(c["name"], c["hours"]) for c in out["courses"]],
                         [("A", 1.0), ("B renamed", 2.0), ("Test course", 4.0)])
        # Nov 30 08:00 to Dec 14 08:00 touches the weeks of Nov 30, Dec 7 and Dec 14.
        self.assertEqual(out["courses"][1]["weeks"], 3)
        self.assertEqual((out["courses"][1]["start"], out["courses"][1]["end"]),
                         ("2026-11-30", "2026-12-14"))

    def test_no_sessions_at_all(self):
        out = self.history([])
        self.assertEqual(out["weeks"], [])
        self.assertEqual(out["total_hours"], 0)
        self.assertIsNone(out["best_week"])
        self.assertIsNone(out["worst_week"])
        self.assertEqual(out["weeks_on_target"], {"hit": 0, "of": 0})
        self.assertEqual([c["name"] for c in out["courses"]], ["Test course"])
        self.assertEqual(out["courses"][0]["hours"], 0)


class Config(unittest.TestCase):
    def setUp(self):
        self.m = load()
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "config.toml")

    def tearDown(self):
        self.dir.cleanup()

    def write(self, text):
        with open(self.path, "w") as fh:
            fh.write(text)

    def test_missing_file_is_unconfigured(self):
        self.assertEqual(self.m.load_config(self.path), {})
        self.assertFalse(self.m.is_configured())

    def test_values_apply(self):
        self.write('[course]\nname = "X"\ntarget_date = 2027-01-31\nweekly_hours = 3\n'
                   '[review]\nintervals = [3, 10]\n[load]\nscan_roots = ["~/code"]\n')
        self.m.apply_config(self.m.load_config(self.path))
        self.assertTrue(self.m.is_configured())
        self.assertEqual(self.m.TARGET_DATE, date(2027, 1, 31))
        self.assertEqual(self.m.TARGET_WEEKLY_HOURS, 3.0)
        self.assertEqual(self.m.REVIEW_INTERVALS, [3, 10])
        self.assertEqual(self.m.SCAN_ROOTS, [os.path.expanduser("~/code")])

    def test_quoted_date_also_works(self):
        self.write('[course]\ntarget_date = "2027-01-31"\n')
        self.m.apply_config(self.m.load_config(self.path))
        self.assertEqual(self.m.TARGET_DATE, date(2027, 1, 31))

    def test_bad_and_unknown_values_fall_back(self):
        self.write('[course]\nweekly_hours = -2\ncolour = "red"\n'
                   '[review]\nintervals = []\n')
        values = self.m.load_config(self.path)
        self.assertEqual(values, {})
        self.assertEqual(self.m.TARGET_WEEKLY_HOURS, 5.0)

    def test_broken_toml_is_not_fatal(self):
        self.write('[course\nname = ')
        self.assertEqual(self.m.load_config(self.path), {})

    def test_written_template_reads_back(self):
        self.write(self.m.config_text('Quote "me"', date(2027, 2, 1), 4.5))
        self.m.apply_config(self.m.load_config(self.path))
        self.assertEqual(self.m.COURSE_NAME, 'Quote "me"')
        self.assertEqual(self.m.TARGET_DATE, date(2027, 2, 1))
        self.assertEqual(self.m.TARGET_WEEKLY_HOURS, 4.5)


class Collect(unittest.TestCase):
    def setUp(self):
        self.m = load()
        self.dir = tempfile.TemporaryDirectory()
        state = self.dir.name
        for name in ("STATE",):
            setattr(self.m, name, state)
        for name, fname in (("PROGRESS", "progress.jsonl"), ("SESSIONS", "sessions.jsonl"),
                            ("ROOMS", "rooms.jsonl"), ("STATS", "stats.json")):
            setattr(self.m, name, os.path.join(state, fname))

    def tearDown(self):
        self.dir.cleanup()

    def test_unconfigured_has_no_course_and_no_load(self):
        stats, _ = self.m.collect()
        self.assertFalse(stats["configured"])
        self.assertIsNone(stats["course"])
        self.assertIsNone(stats["load"])
        self.assertIn("stale_after", stats)
        self.assertEqual(stats["sessions"]["nudge_minutes"], 180)

    def test_configured_with_no_data(self):
        self.m.TARGET_DATE = date(2027, 1, 1)
        stats, _ = self.m.collect()
        self.assertTrue(stats["configured"])
        self.assertEqual(stats["course"]["percent"], 0)
        self.assertEqual(stats["course"]["status"], "unknown")


class Commands(unittest.TestCase):
    """Commands that append to the logs, run against a temp dir."""

    def setUp(self):
        self.m = load()
        self.dir = tempfile.TemporaryDirectory()
        self.m.STATE = self.dir.name
        for name, fname in (("PROGRESS", "progress.jsonl"), ("SESSIONS", "sessions.jsonl"),
                            ("ROOMS", "rooms.jsonl"), ("STATS", "stats.json"),
                            ("CONFIG", "config.toml")):
            setattr(self.m, name, os.path.join(self.dir.name, fname))
        self.m.TARGET_DATE = FUTURE
        self.m.COURSE_NAME = "Test course"
        self.out = contextlib.ExitStack()
        self.out.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.out.enter_context(contextlib.redirect_stderr(io.StringIO()))

    def tearDown(self):
        self.out.close()
        self.dir.cleanup()

    def rooms(self, *names):
        for n in names:
            self.m.append_jsonl(self.m.ROOMS, {"room": n, "completed": "2026-09-01",
                                               "reviews": []})

    def reviewed(self):
        return {n: e["reviews"] for n, e in
                self.m.fold_rooms(self.m.read_jsonl(self.m.ROOMS)).items()}

    def config(self, name):
        with open(self.m.CONFIG, "w") as fh:
            fh.write(self.m.config_text(name, FUTURE, 5))

    def test_review_several_at_once(self):
        self.rooms("Nmap: The Basics", "Hashing Basics", "Cryptography Basics")
        self.assertEqual(self.m.cmd_review(["nmap,", "hashing,", "crypto"]), 0)
        self.assertTrue(all(len(r) == 1 for r in self.reviewed().values()))

    def test_review_with_a_bad_name_clears_nothing(self):
        self.rooms("Nmap: The Basics", "Hashing Basics")
        self.assertEqual(self.m.cmd_review(["nmap, nope"]), 1)
        self.assertTrue(all(r == [] for r in self.reviewed().values()))

    def test_single_review_with_spaces_still_works(self):
        self.rooms("Nmap: The Basics")
        self.assertEqual(self.m.cmd_review(["nmap:", "the", "basics"]), 0)
        self.assertEqual(len(self.reviewed()["Nmap: The Basics"]), 1)

    def test_course_new_writes_the_marker(self):
        self.config("Old course")
        rc = self.m.cmd_course(["new", "--course", "Jr PT", "--target", LATER.isoformat(), "--yes"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.m.read_jsonl(self.m.PROGRESS)[-1]["course_start"], "Jr PT")

    def test_reconfigure_rename_keeps_history(self):
        # The typo case: renaming must not start a new course.
        self.config("Cyber Securty 101")
        self.m.append_jsonl(self.m.PROGRESS, {"date": "2026-12-01", "percent": 80})
        opts = self.m.parse_setup_opts(["--reconfigure", "--course", "Cyber Security 101",
                                        "--target", LATER.isoformat(), "--yes"])
        self.assertEqual(self.m.setup_config(opts), 0)
        rows = self.m.read_jsonl(self.m.PROGRESS)
        self.assertFalse(any("course_start" in r for r in rows))
        self.assertEqual(len(self.m.current_course_rows(rows)), 1)

    def test_course_new_needs_setup_first(self):
        self.assertEqual(self.m.cmd_course(["new", "--yes"]), 1)

    def test_course_new_records_previous_and_when(self):
        self.config("Old course")
        self.m.apply_config(self.m.load_config())  # as main() does
        self.m.cmd_course(["new", "--course", "Jr PT", "--target", FUTURE.isoformat(), "--yes"])
        marker = self.m.read_jsonl(self.m.PROGRESS)[-1]
        self.assertEqual(marker["previous"], "Old course")
        self.assertEqual(marker["course_start"], "Jr PT")
        self.assertIsNotNone(self.m.parse_dt(marker["at"]).tzinfo)

    def test_history_command_prints(self):
        self.m.append_jsonl(self.m.SESSIONS, hours_on(date.today(), 1, start_hour=0))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(self.m.cmd_history([]), 0)
        self.assertIn("courses", buf.getvalue())
        self.assertIn("Test course", buf.getvalue())


# A config a user has lived with: a trailing comment on a course line,
# non-default keys in other sections, and comments everywhere.
LIVED_IN = '''\
# my studydash config

[course]
name = "Cyber Security 101"   # first path
target_date = 2026-12-31          # YYYY-MM-DD
weekly_hours = 5           # hours

[review]
intervals = [3, 14, 60]
# cold_days = 90

[load]
scan_roots = ["~/Work", "~/Projects"]
'''

COURSE_KEYS = ("name", "target_date", "weekly_hours")


def without_course_values(text):
    """Every line except the [course] value lines, for byte comparison."""
    out, section = [], None
    for line in text.splitlines(keepends=True):
        s = line.strip()
        if s.startswith("["):
            section = s
        if section == "[course]" and s.split("=")[0].strip() in COURSE_KEYS:
            continue
        out.append(line)
    return "".join(out)


class ConfigEdit(Commands):
    """`course new` and `setup --reconfigure` change [course] and nothing else.

    Every check runs through both entry points: they share setup_config, but
    a later change could split them.
    """

    # Commands' own tests are not re-run here.
    test_review_several_at_once = None
    test_review_with_a_bad_name_clears_nothing = None
    test_single_review_with_spaces_still_works = None
    test_course_new_writes_the_marker = None
    test_reconfigure_rename_keeps_history = None
    test_course_new_needs_setup_first = None

    def write(self, text):
        with open(self.m.CONFIG, "w", encoding="utf-8") as fh:
            fh.write(text)

    def read(self):
        with open(self.m.CONFIG, encoding="utf-8") as fh:
            return fh.read()

    def change(self, via, name="Jr Penetration Tester", weekly="7.5"):
        flags = ["--course", name, "--target", LATER.isoformat(), "--weekly-hours", weekly, "--yes"]
        if via == "course new":
            return self.m.cmd_course(["new"] + flags)
        return self.m.setup_config(self.m.parse_setup_opts(["--reconfigure"] + flags))

    def course(self):
        return self.m.load_config()

    def each_way(self):
        for via in ("course new", "reconfigure"):
            with self.subTest(via=via):
                yield via

    def test_course_values_change(self):
        for via in self.each_way():
            self.write(LIVED_IN)
            self.assertEqual(self.change(via), 0)
            c = self.course()
            self.assertEqual(c[("course", "name")], "Jr Penetration Tester")
            self.assertEqual(c[("course", "target_date")], LATER)
            self.assertEqual(c[("course", "weekly_hours")], 7.5)

    def test_everything_else_is_byte_for_byte(self):
        for via in self.each_way():
            self.write(LIVED_IN)
            self.change(via)
            after = self.read()
            self.assertEqual(without_course_values(after), without_course_values(LIVED_IN))
            # Trailing comments on the changed lines survive too.
            self.assertIn('name = "Jr Penetration Tester"   # first path\n', after)
            self.assertIn("weekly_hours = 7.5           # hours\n", after)
            self.assertEqual(self.course()[("load", "scan_roots")],
                             [os.path.expanduser("~/Work"), os.path.expanduser("~/Projects")])
            self.assertEqual(self.course()[("review", "intervals")], [3, 14, 60])

    def test_missing_weekly_hours_is_inserted(self):
        text = LIVED_IN.replace("weekly_hours = 5           # hours\n", "")
        for via in self.each_way():
            self.write(text)
            self.assertEqual(self.change(via), 0)
            after = self.read()
            self.assertEqual(self.course()[("course", "weekly_hours")], 7.5)
            self.assertEqual(without_course_values(after), without_course_values(text))
            # Inside [course], before the blank line that ends it.
            self.assertIn("# YYYY-MM-DD\nweekly_hours = 7.5\n\n[review]", after)

    def test_commented_weekly_hours_is_left_and_a_line_inserted(self):
        text = LIVED_IN.replace("weekly_hours = 5           # hours\n", "# weekly_hours = 3\n")
        for via in self.each_way():
            self.write(text)
            self.assertEqual(self.change(via), 0)
            after = self.read()
            self.assertIn("# weekly_hours = 3\nweekly_hours = 7.5\n", after)
            self.assertEqual(self.course()[("course", "weekly_hours")], 7.5)

    def test_name_with_quotes_and_backslash(self):
        name = 'The "Real" C:\\ Course # 2'
        for via in self.each_way():
            self.write(LIVED_IN)
            self.assertEqual(self.change(via, name=name), 0)
            self.assertEqual(self.course()[("course", "name")], name)
            # And a second change reads that awkward name back and replaces it.
            self.assertEqual(self.change(via, name="Plain"), 0)
            self.assertEqual(self.course()[("course", "name")], "Plain")
            self.assertEqual(without_course_values(self.read()),
                             without_course_values(LIVED_IN))

    def test_missing_course_section_is_added(self):
        text = "[load]\nscan_roots = [\"~/Work\"]\n"
        for via in self.each_way():
            self.write(text)
            self.assertEqual(self.change(via), 0)
            self.assertTrue(self.read().startswith(text))
            self.assertEqual(self.course()[("course", "name")], "Jr Penetration Tester")

    def test_failed_read_back_leaves_the_file_alone(self):
        for via in self.each_way():
            self.write(LIVED_IN)
            before = os.listdir(self.dir.name)
            real = self.m.set_course_values
            self.m.set_course_values = lambda *a: (None, "forced failure")
            try:
                self.assertNotEqual(self.change(via), 0)
            finally:
                self.m.set_course_values = real
            self.assertEqual(self.read(), LIVED_IN)
            self.assertEqual(sorted(os.listdir(self.dir.name)), sorted(before))
            # course new must not start a course whose config was not written.
            self.assertFalse(any("course_start" in r
                                 for r in self.m.read_jsonl(self.m.PROGRESS)))

    def test_duplicate_course_table_is_refused(self):
        text = LIVED_IN + '\n[course]\nname = "Again"\n'
        new, reason = self.m.set_course_values(text, "X", LATER, 5.0)
        self.assertIsNone(new)
        self.assertIn("TOML", reason)

    def test_dotted_course_key_outside_the_table_is_refused(self):
        text = 'course.name = "Old"\n\n[load]\nscan_roots = ["~/Work"]\n'
        new, reason = self.m.set_course_values(text, "X", LATER, 5.0)
        self.assertIsNone(new)
        self.assertTrue(reason)
        for via in self.each_way():
            self.write(text)
            self.assertNotEqual(self.change(via), 0)
            self.assertEqual(self.read(), text)

    def test_interactive_weekly_prompt_defaults_to_current_value(self):
        text = LIVED_IN.replace("weekly_hours = 5 ", "weekly_hours = 7.5")
        for via in self.each_way():
            self.write(text)
            flags = ["--course", "Jr", "--target", LATER.isoformat()]
            prompts = []

            def answer(prompt):
                prompts.append(prompt)
                return ""  # Enter: keep the default

            tty = mock.Mock()
            tty.isatty.return_value = True
            with mock.patch.object(self.m.sys, "stdin", tty), \
                    mock.patch("builtins.input", answer):
                if via == "course new":
                    rc = self.m.cmd_course(["new"] + flags)
                else:
                    rc = self.m.setup_config(self.m.parse_setup_opts(["--reconfigure"] + flags))
            self.assertEqual(rc, 0)
            self.assertEqual(prompts, ["Study hours per week [7.5]: "])
            self.assertEqual(self.course()[("course", "weekly_hours")], 7.5)

    def test_only_the_three_newest_backups_are_kept(self):
        self.write(LIVED_IN)
        for stamp in (100, 200, 300, 400, 500):
            open(self.m.CONFIG + ".bak.%d" % stamp, "w").close()
        open(self.m.CONFIG + ".bak.notes", "w").close()
        self.change("course new")
        left = sorted(f for f in os.listdir(self.dir.name) if f.startswith("config.toml.bak."))
        stamps = sorted(int(f.rsplit(".", 1)[1]) for f in left if f.rsplit(".", 1)[1].isdigit())
        self.assertEqual(len(stamps), 3)
        self.assertEqual(stamps[:2], [400, 500])  # the newest two old ones
        self.assertGreater(stamps[2], 500)        # plus the one just made
        self.assertIn("config.toml.bak.notes", left)

    def test_a_backup_is_kept(self):
        self.write(LIVED_IN)
        self.change("course new")
        backups = [f for f in os.listdir(self.dir.name) if f.startswith("config.toml.bak.")]
        self.assertEqual(len(backups), 1)


if __name__ == "__main__":
    unittest.main()
