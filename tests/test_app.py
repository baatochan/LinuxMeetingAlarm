# SPDX-License-Identifier: MIT
import signal
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QPushButton

from meeting_alarm.app import (
    AlarmApp,
    create_qt_app,
    exit_after_error,
    open_link,
    quit_soon,
    run_app,
    run_test_alarm,
)
from meeting_alarm.config import Config
from meeting_alarm.rules import Choices, EventChoice
from meeting_alarm.store import SavedCalendar, Store, StoreError

from .examples import example_meeting
from .qt import qt_app, wait_until


def meeting_starting_in(minutes, **changes):
    start = datetime.now(UTC) + timedelta(minutes=minutes)
    end = start + timedelta(minutes=30)
    return example_meeting(start=start, end=end, **changes)


class AlarmAppTest(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.store = Store(Path(temp_dir.name))
        self.sound = self.patch("LoopingSound").return_value
        self.window = self.patch("AlarmWindow").return_value
        self.open_link = self.patch("open_link", return_value=True)
        self.app = self.create_app()

    def patch(self, name, **options):
        patcher = patch(f"meeting_alarm.app.{name}", **options)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def create_app(self):
        return AlarmApp(Config(calendar_client=Path("server.py")), self.store)

    def ring_for(self, *meetings):
        """Let the app find the meetings, and return the alarm that it shows."""
        self.app._on_calendar_fetched(list(meetings))
        self.app.refresh()
        return self.window.show_alarm.call_args.args[0]

    def assert_ringing(self, app, expected):
        self.sound.reset_mock()
        self.window.reset_mock()
        app.refresh()
        self.assertEqual(self.sound.start.called, expected)
        self.assertEqual(self.window.show_alarm.called, expected)
        self.assertEqual(self.sound.stop.called, not expected)
        self.assertEqual(self.window.dismiss.called, not expected)

    def test_silent_without_a_due_meeting(self):
        self.app._on_calendar_fetched([meeting_starting_in(60)])
        self.assert_ringing(self.app, False)

    def test_got_it_silences_this_stage_only(self):
        meeting = meeting_starting_in(5)
        alarm = self.ring_for(meeting)
        self.app._on_got_it(alarm)
        self.assert_ringing(self.app, False)
        with patch("meeting_alarm.app.datetime") as clock:
            clock.now.return_value = meeting.start - timedelta(minutes=1)
            self.assert_ringing(self.app, True)

    def test_join_opens_the_link_and_stops_all_stages(self):
        meeting = meeting_starting_in(5, join_url="https://example.com/join")
        self.app._on_join(self.ring_for(meeting))
        self.open_link.assert_called_once_with("https://example.com/join")
        with patch("meeting_alarm.app.datetime") as clock:
            clock.now.return_value = meeting.start
            self.assert_ringing(self.app, False)

    def test_failed_join_keeps_ringing(self):
        self.open_link.return_value = False
        alarm = self.ring_for(meeting_starting_in(5, join_url="https://example.com"))
        with self.assertLogs("meeting_alarm.app", "ERROR"):
            self.app._on_join(alarm)
        self.assert_ringing(self.app, True)

    def test_skip_is_saved(self):
        self.app._on_skip(self.ring_for(meeting_starting_in(5)))
        self.assert_ringing(self.app, False)
        self.assertEqual(
            self.store.load_choices(), Choices(events={"event-1": EventChoice.SKIP})
        )

    def test_mute_series_also_beats_an_earlier_always_ring(self):
        self.store.save_choices(Choices(events={"event-1": EventChoice.ALWAYS_RING}))
        self.app = self.create_app()
        self.app._on_mute_series(
            self.ring_for(meeting_starting_in(5, series_id="series-1"))
        )
        self.assert_ringing(self.app, False)
        self.assertEqual(self.store.load_choices(), Choices(muted_series={"series-1"}))

    def test_overlapping_meetings_are_shown_one_after_another(self):
        first = meeting_starting_in(1, id="first")
        second = meeting_starting_in(3, id="second")
        alarm = self.ring_for(second, first)
        self.assertEqual(alarm.meeting, first)
        self.assertEqual(self.window.show_alarm.call_args.args[2], 1)

        self.app._on_got_it(alarm)
        self.assertEqual(self.window.show_alarm.call_args.args[0].meeting, second)
        self.assertEqual(self.window.show_alarm.call_args.args[2], 0)
        self.sound.stop.assert_not_called()

    def test_restart_remembers_reactions_and_works_without_the_calendar(self):
        handled = meeting_starting_in(5, id="handled")
        waiting = meeting_starting_in(5, id="waiting")
        self.app._on_got_it(self.ring_for(handled))
        self.assert_ringing(self.create_app(), False)
        self.app._on_calendar_fetched([handled, waiting])
        self.assert_ringing(self.create_app(), True)

    def test_forgets_reactions_to_meetings_that_left_the_calendar(self):
        self.app._on_got_it(self.ring_for(meeting_starting_in(5, id="old")))
        self.app._on_got_it(self.ring_for(meeting_starting_in(5, id="new")))
        self.assertEqual(list(self.store.load_handled()), ["new"])

    def test_failed_saves_do_not_stop_the_app(self):
        error = StoreError("disk full")
        for name in ("save_calendar", "save_handled", "save_choices"):
            patcher = patch.object(self.store, name, side_effect=error)
            patcher.start()
            self.addCleanup(patcher.stop)
        with self.assertLogs("meeting_alarm.app", "WARNING"):
            first = self.ring_for(meeting_starting_in(5))
            self.app._on_got_it(first)
            self.assert_ringing(self.app, False)
            second = self.ring_for(meeting_starting_in(5, id="event-2"))
            self.app._on_skip(second)
            self.assert_ringing(self.app, False)

    def test_damaged_files_do_not_stop_the_app(self):
        meeting = meeting_starting_in(5)
        self.store.save_calendar(SavedCalendar(datetime.now(UTC), [meeting]))
        error = StoreError("damaged")
        with (
            patch.object(self.store, "load_choices", side_effect=error),
            patch.object(self.store, "load_handled", side_effect=error),
            self.assertLogs("meeting_alarm.app", "WARNING"),
        ):
            app = self.create_app()
        self.assert_ringing(app, True)


class WholeAppTest(unittest.TestCase):
    """Uses the real window, timers and calendar thread, but no sound or network."""

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.store = Store(Path(temp_dir.name))
        self.patch("ui.alarm_window.IGNORE_CLICKS_SECONDS", 0)
        self.patch("app.TICK_INTERVAL_MS", 10)
        self.patch("calendar_poller.load_client")
        self.fetch_meetings = self.patch("calendar_poller.fetch_meetings")
        self.open_link = self.patch("app.open_link", return_value=True)
        self.sound_class = self.patch("app.LoopingSound")
        self.sound_class.return_value.problem = "Speakers are muted."
        self.volume_class = self.patch("app.AlarmVolume")
        self.config = Config(
            Path("server.py"),
            sound_output="speakers",
            alarm_sound="Krypton",
            alarm_volume=80,
        )

    def patch(self, name, *arguments, **options):
        patcher = patch(f"meeting_alarm.{name}", *arguments, **options)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def start_app(self, *meetings):
        self.fetch_meetings.return_value = list(meetings)
        app = AlarmApp(self.config, self.store)

        def stop_app():
            app.stop()
            app._window.dismiss()

        self.addCleanup(stop_app)
        app.start()
        self.assertTrue(wait_until(app._window.isVisible))
        return app

    def click(self, window, text):
        [button] = [b for b in window.findChildren(QPushButton) if b.text() == text]
        button.click()

    def test_every_button_works(self):
        meeting = meeting_starting_in(
            5, series_id="series-1", join_url="https://example.com"
        )
        silenced_stage = meeting.start - timedelta(minutes=10)
        no_choices = Choices()
        skipped = Choices(events={"event-1": EventChoice.SKIP})
        muted = Choices(muted_series={"series-1"})
        expected = {
            "Got it": (silenced_stage, no_choices, False),
            "Join": (meeting.start, no_choices, True),
            "Skip this meeting": (None, skipped, False),
            "Mute series": (None, muted, False),
        }
        for text, (handled_until, choices, opens_link) in expected.items():
            with self.subTest(button=text):
                self.store.save_choices(Choices())
                self.store.save_handled({})
                self.open_link.reset_mock()
                app = self.start_app(meeting)
                self.click(app._window, text)

                self.assertFalse(app._window.isVisible())
                handled = self.store.load_handled().get("event-1")
                self.assertEqual(handled and handled.until, handled_until)
                self.assertEqual(self.store.load_choices(), choices)
                self.assertEqual(self.open_link.called, opens_link)

    def test_sound_follows_the_settings_and_shows_its_problems(self):
        app = self.start_app(meeting_starting_in(5))
        self.volume_class.assert_called_once_with("speakers", 80, self.store)
        self.sound_class.assert_called_once_with(
            "Krypton", "speakers", self.volume_class.return_value
        )
        self.assertEqual(app._window._warning.text(), "Speakers are muted.")

    def test_test_alarm_ends_with_any_button(self):
        self.patch("app.create_qt_app", return_value=qt_app)
        clicked = []

        def click_got_it():
            [window] = [w for w in qt_app.topLevelWidgets() if w.isVisible()]
            clicked.append(window)
            self.click(window, "Got it")

        QTimer.singleShot(50, click_got_it)
        self.assertEqual(run_test_alarm(self.config, self.store, 2), 0)
        self.assertEqual(len(clicked), 1)
        self.sound_class.return_value.stop.assert_called_once()

    def test_sound_stops_when_the_app_is_stopped(self):
        self.fetch_meetings.return_value = [meeting_starting_in(5)]
        self.patch("app.create_qt_app", return_value=qt_app)
        sound = self.sound_class.return_value
        sound.start.side_effect = qt_app.quit
        self.assertEqual(run_app(self.config, self.store), 0)
        sound.stop.assert_called()
        [w.dismiss() for w in qt_app.topLevelWidgets() if w.isVisible()]


class UnexpectedErrorTest(unittest.TestCase):
    def set_up_app(self, current_handler=signal.SIG_DFL):
        """Prepare the app without touching Qt or the real signal handlers."""
        with (
            patch.object(sys, "excepthook"),
            patch("meeting_alarm.app.QApplication"),
            patch("meeting_alarm.app.signal.getsignal", return_value=current_handler),
            patch("meeting_alarm.app.signal.signal") as set_handler,
        ):
            create_qt_app()
            return sys.excepthook, [call.args for call in set_handler.mock_calls]

    def test_app_handles_unexpected_errors_and_signals(self):
        error_handler, signal_handlers = self.set_up_app()
        self.assertIs(error_handler, exit_after_error)
        signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
        self.assertEqual(signal_handlers, [(number, quit_soon) for number in signals])

    def test_ignored_signals_stay_ignored(self):
        _, signal_handlers = self.set_up_app(current_handler=signal.SIG_IGN)
        self.assertEqual(signal_handlers, [])

    def test_app_can_be_stopped_before_qt_runs(self):
        too_late = QTimer(singleShot=True)
        too_late.timeout.connect(lambda: qt_app.exit(1))
        too_late.start(2000)
        quit_soon()
        self.assertEqual(qt_app.exec(), 0)
        too_late.stop()

    def test_app_exits_with_a_failure(self):
        error = ValueError("unexpected")
        with (
            patch("sys.__excepthook__") as print_error,
            patch("meeting_alarm.app.QApplication.exit") as exit_app,
        ):
            exit_after_error(ValueError, error, None)
        print_error.assert_called_once_with(ValueError, error, None)
        exit_app.assert_called_once_with(1)


class OpenLinkTest(unittest.TestCase):
    def setUp(self):
        self.which = self.patch("shutil.which", return_value="/usr/bin/microsoft-edge")
        self.start = self.patch("QProcess.startDetached", return_value=True)
        self.default_browser = self.patch("QDesktopServices.openUrl", return_value=True)

    def patch(self, name, **options):
        patcher = patch(f"meeting_alarm.app.{name}", **options)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_prefers_edge(self):
        self.assertTrue(open_link("https://example.com"))
        self.start.assert_called_once_with(
            "/usr/bin/microsoft-edge", ["https://example.com"]
        )
        self.default_browser.assert_not_called()

    def test_uses_the_default_browser_without_edge(self):
        self.which.return_value = None
        self.assertTrue(open_link("https://example.com"))
        self.default_browser.assert_called_once()

    def test_reports_a_failure(self):
        self.start.return_value = False
        self.default_browser.return_value = False
        self.assertFalse(open_link("https://example.com"))


if __name__ == "__main__":
    unittest.main()
