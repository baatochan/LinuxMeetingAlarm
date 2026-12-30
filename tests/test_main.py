# SPDX-License-Identifier: MIT
import io
import os
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import ANY, patch

from meeting_alarm.__main__ import format_meetings, list_meetings, main
from meeting_alarm.autostart import AutostartError
from meeting_alarm.calendar_source import CalendarError
from meeting_alarm.config import ConfigError
from meeting_alarm.rules import Choices
from meeting_alarm.single_instance import single_instance
from meeting_alarm.store import SavedCalendar, Store, StoreError, state_dir

from .examples import NOW, example_meeting


class FormatMeetingsTest(unittest.TestCase):
    def use_timezone(self, name):
        environment = patch.dict(os.environ, {"TZ": name})
        environment.start()
        # Cleanups run last to first, so the timezone is reloaded after the restore.
        self.addCleanup(time.tzset)
        self.addCleanup(environment.stop)
        time.tzset()

    def test_times_are_local_and_grouped_by_day(self):
        self.use_timezone("Europe/Warsaw")
        first = example_meeting(title="First", series_id="series-1")
        second = example_meeting(
            title="Second",
            start=first.start + timedelta(days=1),
            end=first.end + timedelta(days=1),
            show_as="free",
        )
        self.assertEqual(
            format_meetings([first, second], Choices()),
            "Monday 07 January\n"
            "  10:00-11:00  Rings    First  (busy, recurring)\n"
            "\n"
            "Tuesday 08 January\n"
            "  10:00-11:00  Silent   Second  (free)",
        )

    def test_all_day_event_keeps_its_date_west_of_utc(self):
        self.use_timezone("America/New_York")
        midnight = datetime(2030, 1, 7, tzinfo=UTC)
        holiday = example_meeting(
            start=midnight, end=midnight + timedelta(days=1), all_day=True
        )
        self.assertIn("Monday 07 January", format_meetings([holiday], Choices()))

    def test_each_day_has_one_heading_west_of_utc(self):
        self.use_timezone("America/New_York")
        midnight = datetime(2030, 1, 8, tzinfo=UTC)
        holiday = example_meeting(start=midnight, all_day=True)
        noon_before = example_meeting(start=midnight - timedelta(hours=7))
        evening_before = example_meeting(start=midnight + timedelta(hours=1))
        text = format_meetings([noon_before, holiday, evening_before], Choices())
        self.assertEqual(text.count("Monday"), 1)
        self.assertEqual(text.count("Tuesday"), 1)

    def test_no_meetings(self):
        self.assertEqual(format_meetings([], Choices()), "No meetings.")


class ListMeetingsTest(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.store = Store(Path(temp_dir.name))
        for name in ("load_config", "load_client"):
            patcher = patch(f"meeting_alarm.__main__.{name}")
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_list(self, **fetch_result):
        """Run the command and return what it printed to stdout and stderr."""
        with (
            patch("meeting_alarm.__main__.fetch_meetings", **fetch_result),
            redirect_stdout(io.StringIO()) as output,
            redirect_stderr(io.StringIO()) as errors,
        ):
            list_meetings(self.store, NOW)
        return output.getvalue(), errors.getvalue()

    def test_fetched_meetings_are_shown_and_saved(self):
        meeting = example_meeting()
        output, errors = self.run_list(return_value=[meeting])
        self.assertIn(meeting.title, output)
        self.assertEqual(errors, "")
        self.assertEqual(self.store.load_calendar(), SavedCalendar(NOW, [meeting]))

    def test_saved_meetings_are_shown_with_a_warning_if_the_calendar_fails(self):
        coming = example_meeting(title="Coming")
        ended = example_meeting(title="Ended", end=NOW - timedelta(minutes=1))
        self.store.save_calendar(SavedCalendar(NOW, [ended, coming]))
        for error in (CalendarError("the cause"), ConfigError("the cause")):
            with self.subTest(error=error):
                output, errors = self.run_list(side_effect=error)
                self.assertIn("Coming", output)
                self.assertNotIn("Ended", output)
                self.assertIn("the cause", errors)
                self.assertIn(f"{NOW.astimezone():%Y-%m-%d %H:%M}", errors)

    def test_fetched_meetings_are_shown_even_if_saving_fails(self):
        meeting = example_meeting()
        with patch.object(self.store, "save_calendar", side_effect=StoreError("full")):
            output, errors = self.run_list(return_value=[meeting])
        self.assertIn(meeting.title, output)
        self.assertIn("full", errors)

    def test_calendar_failure_without_a_saved_copy_is_an_error(self):
        with self.assertRaises(StoreError):
            self.run_list(side_effect=CalendarError("offline"))


class MainTest(unittest.TestCase):
    def run_main(self, *arguments, **list_result):
        with (
            patch("sys.argv", ["meeting_alarm", *(arguments or ["list"])]),
            patch("meeting_alarm.__main__.list_meetings", **list_result),
            redirect_stderr(io.StringIO()) as errors,
        ):
            return main(), errors.getvalue()

    def test_success(self):
        self.assertEqual(self.run_main(), (0, ""))

    def test_errors_are_shown_and_change_the_exit_code(self):
        result = self.run_main(side_effect=StoreError("damaged"))
        self.assertEqual(result, (1, "Error: damaged\n"))

    def test_alarms_need_a_config(self):
        for command, exit_code in (("run", 2), ("test-alarm", 1)):
            with (
                self.subTest(command=command),
                patch(
                    "meeting_alarm.__main__.load_config", side_effect=ConfigError("x")
                ),
            ):
                self.assertEqual(self.run_main(command), (exit_code, "Error: x\n"))

    def test_app_runs_only_once(self):
        with (
            single_instance(state_dir()),
            patch("meeting_alarm.__main__.run_app") as run_app,
        ):
            exit_code, errors = self.run_main("run")
        self.assertEqual(exit_code, 2)
        self.assertIn("already running", errors)
        run_app.assert_not_called()

    def test_run_returns_the_exit_code_of_the_app(self):
        with (
            patch("meeting_alarm.__main__.load_config"),
            patch("meeting_alarm.__main__.run_app", return_value=1),
        ):
            self.assertEqual(self.run_main("run"), (1, ""))

    def run_autostart(self, state, **turn_on_result):
        """Return the exit code, the errors, and which functions were called."""
        with (
            patch("meeting_alarm.__main__.load_config"),
            patch("meeting_alarm.__main__.turn_on", **turn_on_result) as turn_on,
            patch("meeting_alarm.__main__.turn_off") as turn_off,
            redirect_stdout(io.StringIO()),
        ):
            result = self.run_main("autostart", state)
        return *result, turn_on.called, turn_off.called

    def test_autostart(self):
        self.assertEqual(self.run_autostart("on"), (0, "", True, False))
        self.assertEqual(self.run_autostart("off"), (0, "", False, True))

    def test_turning_autostart_off_mentions_a_copy_that_still_runs(self):
        for running in (False, True):
            with (
                self.subTest(running=running),
                patch("meeting_alarm.__main__.turn_off"),
                patch("meeting_alarm.__main__.is_running", return_value=running),
                redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(self.run_main("autostart", "off"), (0, ""))
                self.assertEqual("still running" in output.getvalue(), running)

    def test_autostart_needs_a_config_and_no_running_app(self):
        with single_instance(state_dir()):
            exit_code, errors, turned_on, _ = self.run_autostart("on")
        self.assertEqual((exit_code, turned_on), (1, False))
        self.assertIn("Quit it first", errors)
        with patch("meeting_alarm.__main__.turn_on") as turn_on:
            exit_code, errors = self.run_main("autostart", "on")
        self.assertEqual(exit_code, 1)
        self.assertIn("does not exist", errors)
        turn_on.assert_not_called()

    def test_failed_autostart_is_reported(self):
        result = self.run_autostart("on", side_effect=AutostartError("x"))
        self.assertEqual(result, (1, "Error: x\n", True, False))

    def test_stage_numbers_start_at_one(self):
        with (
            patch("meeting_alarm.__main__.load_config") as load_config,
            patch("meeting_alarm.__main__.run_test_alarm", return_value=0) as run,
        ):
            self.run_main("test-alarm", "--stage", "3")
        run.assert_called_once_with(load_config.return_value, ANY, stage_index=2)


if __name__ == "__main__":
    unittest.main()
