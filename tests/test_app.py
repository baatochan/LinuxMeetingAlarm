# SPDX-License-Identifier: MIT
import signal
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import call, patch

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QPushButton

from meeting_alarm.app import (
    AlarmApp,
    create_qt_app,
    example_alarm,
    exit_after_error,
    quit_soon,
    run_app,
    run_test_alarm,
)
from meeting_alarm.browsers import BROWSERS
from meeting_alarm.config import Config, LastAlarm, PhoneSettings, Stage
from meeting_alarm.pipewire import PipeWireError
from meeting_alarm.rules import Choices, EventChoice
from meeting_alarm.store import SavedCalendar, Store, StoreError
from meeting_alarm.summary import TrayState

from .examples import example_meeting
from .kdeconnect import FakeKdeConnect
from .pipewire import FakePipeWire, stream
from .qt import close_windows, qt_app, wait_until


def meeting_starting_in(minutes, **changes):
    start = datetime.now(UTC) + timedelta(minutes=minutes)
    end = start + timedelta(minutes=30)
    return example_meeting(start=start, end=end, **changes)


class AlarmAppTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(close_windows)
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.store = Store(Path(temp_dir.name))
        self.pipewire = FakePipeWire(self)
        self.kdeconnect = FakeKdeConnect(self)
        self.sound_class = self.patch("LoopingSound")
        self.sound = self.sound_class.return_value
        self.sound.problem = None
        self.window = self.patch("AlarmWindow").return_value
        self.open_link = self.patch("open_link", return_value=True)
        self.app = self.create_app()
        # The time of the last simulated refresh, or None for the real time.
        self.simulated_time = None

    def patch(self, name, **options):
        patcher = patch(f"meeting_alarm.app.{name}", **options)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def create_app(self):
        return AlarmApp(Config(calendar_client=Path("server.py")), self.store)

    def react(self, reaction, alarm):
        """Do the same as a click on one of the buttons in the alarm window."""
        with patch("meeting_alarm.app.datetime") as clock:
            clock.now.return_value = self.simulated_time or datetime.now(UTC)
            self.app._on_reaction(getattr(self.app, f"_on_{reaction}"), alarm)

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
        self.react("got_it", alarm)
        self.assert_ringing(self.app, False)
        with patch("meeting_alarm.app.datetime") as clock:
            clock.now.return_value = meeting.start - timedelta(minutes=1)
            self.assert_ringing(self.app, True)

    def join_early(self):
        """Return a meeting whose link was opened 5 minutes before the start."""
        meeting = meeting_starting_in(5, join_url="https://example.com/join")
        self.react("join", self.ring_for(meeting))
        self.open_link.assert_called_once_with(
            "https://example.com/join", BROWSERS["Edge"]
        )
        two_minutes_before = meeting.start - timedelta(minutes=2)
        self.assertIsNone(self.refresh_at(two_minutes_before, False))
        return meeting

    def test_start_rings_after_an_early_join_if_the_user_left_again(self):
        meeting = self.join_early()
        self.app = self.create_app()
        self.assertEqual(self.refresh_at(meeting.start, False), "event-1")
        self.react("got_it", self.window.show_alarm.call_args.args[0])
        self.assertIsNone(self.refresh_at(meeting.start + timedelta(seconds=1), False))

    def test_start_is_silent_after_an_early_join_if_the_user_stayed(self):
        meeting = self.join_early()
        for second in range(-10, 60):
            moment = meeting.start + timedelta(seconds=second)
            self.assertIsNone(self.refresh_at(moment, second < 5))
        last_alarm_at = meeting.start + timedelta(minutes=2)
        self.assertEqual(self.refresh_at(last_alarm_at, False), "event-1")

    def test_start_rings_during_an_older_call_after_got_it(self):
        meeting = meeting_starting_in(5, join_url="https://example.com/join")
        self.react("got_it", self.ring_for(meeting))
        for second in range(-10, 1):
            moment = meeting.start + timedelta(seconds=second)
            ringing = self.refresh_at(moment, True)
            if second == -10:
                self.react("got_it", self.window.show_alarm.call_args.args[0])
        self.assertEqual(ringing, "event-1")

    def test_start_does_not_cover_teams_right_after_join(self):
        meeting = meeting_starting_in(0.9, join_url="https://example.com/join")
        self.react("join", self.ring_for(meeting))
        self.assertIsNone(self.refresh_at(meeting.start, False))

    def test_failed_join_keeps_ringing(self):
        self.open_link.return_value = False
        alarm = self.ring_for(meeting_starting_in(5, join_url="https://example.com"))
        with self.assertLogs("meeting_alarm.app", "ERROR"):
            self.react("join", alarm)
        self.assert_ringing(self.app, True)

    def test_skip_is_saved(self):
        self.react("skip", self.ring_for(meeting_starting_in(5)))
        self.assert_ringing(self.app, False)
        self.assertEqual(
            self.store.load_choices(), Choices(events={"event-1": EventChoice.SKIP})
        )

    def test_mute_series_also_beats_an_earlier_always_ring(self):
        self.store.save_choices(Choices(events={"event-1": EventChoice.ALWAYS_RING}))
        self.app = self.create_app()
        alarm = self.ring_for(meeting_starting_in(5, series_id="series-1"))
        self.react("mute_series", alarm)
        self.assert_ringing(self.app, False)
        self.assertEqual(self.store.load_choices(), Choices(muted_series={"series-1"}))

    def test_overlapping_meetings_are_shown_one_after_another(self):
        first = meeting_starting_in(1, id="first")
        second = meeting_starting_in(3, id="second")
        alarm = self.ring_for(second, first)
        self.assertEqual(alarm.meeting, first)
        self.assertEqual(self.window.show_alarm.call_args.args[2], 1)

        self.react("got_it", alarm)
        self.assertEqual(self.window.show_alarm.call_args.args[0].meeting, second)
        self.assertEqual(self.window.show_alarm.call_args.args[2], 0)
        self.sound.stop.assert_not_called()

    def test_restart_remembers_reactions_and_works_without_the_calendar(self):
        handled = meeting_starting_in(5, id="handled")
        waiting = meeting_starting_in(5, id="waiting")
        self.react("got_it", self.ring_for(handled))
        self.assert_ringing(self.create_app(), False)
        self.app._on_calendar_fetched([handled, waiting])
        self.assert_ringing(self.create_app(), True)

    def test_forgets_reactions_to_meetings_that_left_the_calendar(self):
        self.react("got_it", self.ring_for(meeting_starting_in(5, id="old")))
        self.react("got_it", self.ring_for(meeting_starting_in(5, id="new")))
        self.assertEqual(list(self.store.load_handled()), ["new"])

    def test_failed_saves_do_not_stop_the_app(self):
        error = StoreError("disk full")
        for name in ("save_calendar", "save_handled", "save_choices"):
            patcher = patch.object(self.store, name, side_effect=error)
            patcher.start()
            self.addCleanup(patcher.stop)
        with self.assertLogs("meeting_alarm.app", "WARNING"):
            first = self.ring_for(meeting_starting_in(5))
            self.react("got_it", first)
            self.assert_ringing(self.app, False)
            second = self.ring_for(meeting_starting_in(5, id="event-2"))
            self.react("skip", second)
            self.assert_ringing(self.app, False)

    def test_damaged_choices_are_kept_and_reported(self):
        self.store.save_choices(Choices())
        self.store._choices_file.write_text("damaged")
        self.store._handled_file.write_text("damaged")
        with self.assertLogs("meeting_alarm.app", "WARNING"):
            self.app = self.create_app()
        self.app._on_calendar_fetched([])
        text = self.shown_state()[1]
        self.assertIn("choices.json", text)
        self.assertNotIn("handled.json", text)
        kept = self.store._choices_file.with_name("choices.damaged.json")
        self.assertEqual(kept.read_text(), "damaged")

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

    def refresh_at(self, moment, in_call):
        """Refresh at the given time, and return the IDs of the ringing meetings."""
        self.simulated_time = moment
        self.pipewire.set_objects([stream(self.pipewire.browser)] if in_call else [])
        self.window.reset_mock()
        with patch("meeting_alarm.app.datetime") as clock:
            clock.now.return_value = moment
            self.app.refresh()
        if not self.window.show_alarm.called:
            return None
        return self.window.show_alarm.call_args.args[0].meeting.id

    def test_joining_a_call_stops_the_alarm_for_good(self):
        meeting = meeting_starting_in(5)
        self.app._on_calendar_fetched([meeting])
        second = timedelta(seconds=1)
        self.assertEqual(self.refresh_at(meeting.start, False), "event-1")
        self.assertIsNone(self.refresh_at(meeting.start + second, True))
        self.assertIsNone(self.refresh_at(meeting.start + 60 * second, False))
        self.assertIsNone(self.refresh_at(meeting.start + 61 * second, False))
        self.app = self.create_app()
        self.assertIsNone(self.refresh_at(meeting.start + 62 * second, False))

    def test_call_that_was_joined_before_the_start_does_not_count(self):
        meeting = meeting_starting_in(5)
        self.app._on_calendar_fetched([meeting])
        for second in (-4, -3, 0, 1, 30):
            moment = meeting.start + timedelta(seconds=second)
            with self.subTest(second=second):
                self.assertEqual(self.refresh_at(moment, second > -4), "event-1")

    def test_joining_the_next_meeting_after_the_previous_one_took_longer(self):
        meeting = meeting_starting_in(5)
        self.app._on_calendar_fetched([meeting])
        in_call = [True] * 10 + [False] * 5 + [True]
        for second, value in enumerate(in_call, -5):
            moment = meeting.start + timedelta(seconds=second)
            ringing = self.refresh_at(moment, value)
        self.assertIsNone(ringing)

    def test_call_before_the_start_does_not_stop_the_early_alarms(self):
        meeting = meeting_starting_in(5)
        self.app._on_calendar_fetched([meeting])
        early = meeting.start - timedelta(minutes=2)
        self.assertEqual(self.refresh_at(early, False), "event-1")
        second = timedelta(seconds=1)
        self.assertEqual(self.refresh_at(early + second, True), "event-1")

    def test_call_does_not_stop_a_meeting_that_starts_later(self):
        first = meeting_starting_in(5, id="first")
        later = meeting_starting_in(6, id="later")
        self.app._on_calendar_fetched([first, later])
        self.refresh_at(first.start, False)
        moment = first.start + timedelta(seconds=1)
        self.assertEqual(self.refresh_at(moment, True), "later")
        self.assertEqual(self.refresh_at(later.start, True), "later")

    def test_joining_a_call_stops_every_meeting_that_has_started(self):
        first = meeting_starting_in(5, id="first")
        second = meeting_starting_in(5, id="second")
        self.app._on_calendar_fetched([first, second])
        start = max(first.start, second.start)
        self.assertIsNotNone(self.refresh_at(start, False))
        self.assertIsNone(self.refresh_at(start + timedelta(seconds=1), True))

    def handled_until_last_alarm(self, reaction):
        """Return a started meeting whose earlier alarms were handled."""
        meeting = meeting_starting_in(5, join_url="https://example.com/join")
        self.app._on_calendar_fetched([meeting])
        self.assertEqual(self.refresh_at(meeting.start, False), "event-1")
        self.react(reaction, self.window.show_alarm.call_args.args[0])
        self.assertIsNone(self.refresh_at(meeting.start + timedelta(seconds=1), False))
        return meeting, meeting.start + timedelta(minutes=2)

    def test_last_alarm_rings_if_the_user_did_not_join(self):
        for reaction in ("got_it", "join"):
            with self.subTest(reaction=reaction):
                _, last_alarm_at = self.handled_until_last_alarm(reaction)
                self.assertEqual(self.refresh_at(last_alarm_at, False), "event-1")
                alarm = self.window.show_alarm.call_args.args[0]
                self.assertTrue(alarm.is_last)
                self.react("got_it", alarm)
                later = last_alarm_at + timedelta(minutes=5)
                self.assertIsNone(self.refresh_at(later, False))
                self.app._handled.clear()

    def test_join_closes_the_last_alarm_too(self):
        _, last_alarm_at = self.handled_until_last_alarm("got_it")
        self.assertEqual(self.refresh_at(last_alarm_at, False), "event-1")
        self.react("join", self.window.show_alarm.call_args.args[0])
        self.assertIsNone(self.refresh_at(last_alarm_at + timedelta(seconds=1), False))

    def test_last_alarm_rings_if_the_user_did_not_stay_in_the_call(self):
        for stays in (True, False):
            self.store.save_handled({})
            self.app = self.create_app()
            meeting = meeting_starting_in(5, join_url="https://example.com/join")
            self.app._on_calendar_fetched([meeting])
            self.assertEqual(self.refresh_at(meeting.start, False), "event-1")
            for second in range(1, 118):
                moment = meeting.start + timedelta(seconds=second)
                self.assertIsNone(self.refresh_at(moment, stays or second < 10))
            for second in range(118, 130):
                moment = meeting.start + timedelta(seconds=second)
                ringing = self.refresh_at(moment, stays)
            with self.subTest(stays=stays):
                self.assertEqual(ringing, None if stays else "event-1")

    def test_older_call_still_counts_just_before_the_meeting_ends(self):
        meeting = meeting_starting_in(5, join_url="https://example.com/join")
        self.app._on_calendar_fetched([meeting])
        for second in range(-10, 0):
            self.refresh_at(meeting.end + timedelta(seconds=second), True)
            alarm = self.window.show_alarm.call_args.args[0]
            with self.subTest(second=second):
                self.assertFalse(alarm.is_last)

    def test_last_alarm_stops_when_checking_for_calls_works_again(self):
        _, last_alarm_at = self.handled_until_last_alarm("got_it")
        with patch("meeting_alarm.calls.is_in_call", side_effect=PipeWireError("x")):
            for second in range(-5, 3):
                moment = last_alarm_at + timedelta(seconds=second)
                ringing = self.refresh_at(moment, True)
        self.assertEqual(ringing, "event-1")
        second = timedelta(seconds=1)
        self.assertIsNone(self.refresh_at(last_alarm_at + 3 * second, True))
        self.assertIsNone(self.refresh_at(last_alarm_at + 60 * second, False))

    def test_any_call_cancels_the_last_alarm_for_good(self):
        _, last_alarm_at = self.handled_until_last_alarm("got_it")
        for second in range(-5, 3):
            moment = last_alarm_at + timedelta(seconds=second)
            self.assertIsNone(self.refresh_at(moment, True))
        for second in range(3, 20):
            moment = last_alarm_at + timedelta(seconds=second)
            self.assertIsNone(self.refresh_at(moment, False))

    def test_call_that_ends_before_the_last_alarm_does_not_cancel_it(self):
        _, last_alarm_at = self.handled_until_last_alarm("got_it")
        ringing = []
        for second in range(-5, 1):
            moment = last_alarm_at + timedelta(seconds=second)
            ringing.append(self.refresh_at(moment, second == -5))
        self.assertEqual(ringing, [None] * 5 + ["event-1"])

    def test_joining_a_call_stops_the_last_alarm(self):
        _, last_alarm_at = self.handled_until_last_alarm("got_it")
        self.refresh_at(last_alarm_at - timedelta(seconds=1), False)
        self.assertEqual(self.refresh_at(last_alarm_at, False), "event-1")
        second = timedelta(seconds=1)
        self.assertIsNone(self.refresh_at(last_alarm_at + second, True))
        self.assertIsNone(self.refresh_at(last_alarm_at + 60 * second, False))

    def test_older_call_does_not_silence_a_start_that_nobody_reacted_to(self):
        meeting = meeting_starting_in(5, join_url="https://example.com/join")
        self.app._on_calendar_fetched([meeting])
        for second in range(-5, 125):
            moment = meeting.start + timedelta(seconds=second)
            ringing = self.refresh_at(moment, True)
        self.assertEqual(ringing, "event-1")
        alarm = self.window.show_alarm.call_args.args[0]
        self.assertFalse(alarm.is_last)
        self.react("got_it", alarm)
        self.assertIsNone(self.refresh_at(moment + timedelta(seconds=1), True))
        self.assertIsNone(self.refresh_at(moment + timedelta(seconds=20), False))

    def test_calls_are_only_looked_for_around_a_start(self):
        meeting = meeting_starting_in(5)
        self.app._on_calendar_fetched([meeting])
        with patch.object(self.app._calls, "check", return_value=None) as check:
            self.refresh_at(meeting.start - timedelta(seconds=6), False)
            check.assert_not_called()
            self.refresh_at(meeting.start - timedelta(seconds=5), False)
            check.assert_called_once()
            self.react("got_it", self.window.show_alarm.call_args.args[0])
            self.refresh_at(meeting.start, False)
            check.reset_mock()
            self.react("got_it", self.window.show_alarm.call_args.args[0])
            self.refresh_at(meeting.start + timedelta(seconds=1), False)
            check.assert_not_called()

    def test_test_alarm_rings_until_any_reaction_and_is_never_saved(self):
        self.app._start_test_alarm()
        self.assert_ringing(self.app, True)
        self.react("skip", self.window.show_alarm.call_args.args[0])
        self.assert_ringing(self.app, False)
        self.assertEqual(self.store.load_choices(), Choices())

    def test_real_alarm_comes_before_a_test_alarm(self):
        self.app._start_test_alarm()
        alarm = self.ring_for(meeting_starting_in(5))
        self.assertEqual(alarm.meeting.id, "event-1")
        self.react("got_it", alarm)
        self.assert_ringing(self.app, False)

    def test_choices_from_the_list_are_saved_and_can_be_undone(self):
        meeting = meeting_starting_in(5, series_id="series-1")
        self.ring_for(meeting)
        change_event = self.app._list.event_choice_changed.emit
        mute_series = self.app._list.series_mute_changed.emit

        change_event(meeting, EventChoice.SKIP)
        self.assert_ringing(self.app, False)
        self.assertEqual(
            self.store.load_choices().events, {"event-1": EventChoice.SKIP}
        )
        change_event(meeting, None)
        self.assert_ringing(self.app, True)
        self.assertEqual(self.store.load_choices(), Choices())

        mute_series(meeting, True)
        self.assert_ringing(self.app, False)
        self.assertEqual(self.store.load_choices().muted_series, {"series-1"})
        change_event(meeting, EventChoice.ALWAYS_RING)
        self.assert_ringing(self.app, True)
        change_event(meeting, None)
        mute_series(meeting, False)
        self.assert_ringing(self.app, True)
        self.assertEqual(self.store.load_choices(), Choices())

    def test_new_settings_are_saved_and_used_at_once(self):
        self.ring_for(meeting_starting_in(5))
        save_config = self.patch("save_config")
        off = tuple(Stage(False, 0) for _ in range(3))
        config = Config(
            Path("server.py"),
            stages=off,
            last_alarm=LastAlarm(False, 2),
            alarm_sound="Oxygen",
        )
        self.app._settings.config_changed.emit(config)
        save_config.assert_called_once_with(config)
        self.assertEqual(self.sound_class.call_args.args[0], "Oxygen")
        self.assert_ringing(self.app, False)

    def test_chosen_browser_is_used_for_calls_and_links(self):
        self.patch("save_config")
        config = Config(Path("server.py"), teams_browser="Firefox")
        self.app._settings.config_changed.emit(config)
        meeting = meeting_starting_in(5, join_url="https://example.com/join")
        self.app._on_calendar_fetched([meeting])
        self.assertEqual(self.refresh_at(meeting.start, True), "event-1")
        second = timedelta(seconds=1)
        self.pipewire.browser = "firefox"
        self.assertIsNone(self.refresh_at(meeting.start + second, True))
        self.app._handled.clear()
        self.refresh_at(meeting.start + 10 * second, False)
        self.react("join", self.window.show_alarm.call_args.args[0])
        self.open_link.assert_called_once_with(meeting.join_url, BROWSERS["Firefox"])

    def test_old_sound_stops_before_the_new_one_is_created(self):
        self.patch("save_config")
        self.sound_class.side_effect = lambda *_: (
            self.sound.stop.assert_called() or self.sound
        )
        self.app._settings.config_changed.emit(Config(Path("server.py")))
        self.assertEqual(self.sound_class.call_count, 2)

    def test_problem_of_the_sound_test_is_shown(self):
        self.sound.problem = "Cannot be played."
        self.app._settings._test_button.click()
        self.assertEqual(self.app._settings._output_note.text(), "Cannot be played.")

    def test_sound_test_gives_way_to_a_real_alarm(self):
        button = self.app._settings._test_button
        button.click()
        self.sound.start.assert_called()
        self.window.show_alarm.assert_not_called()
        button.click()
        self.sound.stop.assert_called()

        button.click()
        self.ring_for(meeting_starting_in(5))
        self.assertFalse(button.isChecked())

    def shown_state(self):
        """Return the state and the text of the tray icon after a refresh."""
        with patch.object(self.app._tray, "update") as update:
            self.app.refresh()
        return update.call_args.args

    def test_tray_shows_the_next_meeting(self):
        self.app._on_calendar_fetched([meeting_starting_in(12)])
        state, text = self.shown_state()
        self.assertEqual(state, TrayState.SOON)
        self.assertIn("Example meeting", text)

    def test_tray_reports_an_outdated_calendar(self):
        with patch("meeting_alarm.app.datetime") as clock:
            clock.now.return_value = datetime.now(UTC) - timedelta(hours=1)
            self.app._on_calendar_fetched([])
        with self.assertLogs("meeting_alarm.app", "WARNING"):
            self.app._calendar.failed.emit("No network.")
        state, text = self.shown_state()
        self.assertEqual(state, TrayState.PROBLEM)
        self.assertIn("No network.", text)

        self.app._on_calendar_fetched([])
        self.assertEqual(self.shown_state()[0], TrayState.NORMAL)

    def test_saved_calendar_can_be_outdated_at_the_start(self):
        read_at = datetime.now(UTC) - timedelta(hours=1)
        self.store.save_calendar(SavedCalendar(read_at, []))
        self.app = self.create_app()
        self.assertEqual(self.shown_state()[0], TrayState.PROBLEM)

    def test_list_shows_problems_and_that_alarms_are_off(self):
        off = tuple(Stage(False, 0) for _ in range(3))
        self.app._config = Config(
            Path("server.py"), stages=off, last_alarm=LastAlarm(False, 2)
        )
        with patch.object(self.app._list, "show_meetings") as show:
            self.app.refresh()
        first, second = show.call_args.args[2]
        self.assertIn("turned off", first)
        self.assertIn("has not been read", second)

    def test_tray_reports_files_that_cannot_be_saved_until_it_works_again(self):
        self.app._on_calendar_fetched([])
        with (
            patch.object(self.store, "save_calendar", side_effect=StoreError("full")),
            self.assertLogs("meeting_alarm.app", "WARNING"),
        ):
            self.app._on_calendar_fetched([])
        state, text = self.shown_state()
        self.assertEqual(state, TrayState.PROBLEM)
        self.assertIn("full", text)
        self.app._on_calendar_fetched([])
        self.assertEqual(self.shown_state()[0], TrayState.NORMAL)

    def test_tray_reports_a_missing_output_until_it_is_connected(self):
        self.app._on_calendar_fetched([])
        self.app._config = Config(Path("server.py"), sound_output="other")
        self.app._check_output()
        self.assertIn("not connected", self.shown_state()[1])
        self.app._config = Config(Path("server.py"), sound_output="speakers")
        self.app._check_output()
        self.assertEqual(self.shown_state()[0], TrayState.NORMAL)

    def test_list_leaves_out_meetings_that_have_ended(self):
        self.app._on_calendar_fetched(
            [meeting_starting_in(-60, id="ended"), meeting_starting_in(-5, id="now")]
        )
        with patch.object(self.app._list, "show_meetings") as show:
            self.app.refresh()
        self.assertEqual([m.id for m in show.call_args.args[0]], ["now"])


class WholeAppTest(unittest.TestCase):
    """Uses the real window, timers and calendar thread, but no sound or network."""

    def setUp(self):
        self.addCleanup(close_windows)
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.store = Store(Path(temp_dir.name))
        self.pipewire = FakePipeWire(self)
        self.kdeconnect = FakeKdeConnect(self)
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
        self.addCleanup(app.stop)
        # Runs first, while the app still keeps its windows alive.
        self.addCleanup(close_windows)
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
            "Join": (meeting.start - timedelta(seconds=1), no_choices, True),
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

    def test_tray_opens_everything(self):
        app = self.start_app(meeting_starting_in(5))
        self.click(app._window, "Got it")
        app._tray.meetings_requested.emit()
        self.assertTrue(app._list.isVisible())
        app._tray.settings_requested.emit()
        self.assertTrue(app._settings.isVisible())

        app._tray.test_alarm_requested.emit()
        self.assertTrue(app._window.isVisible())
        self.assertFalse(app._list.isVisible(), "would swallow the first click")
        self.click(app._window, "Join")
        self.assertFalse(app._window.isVisible())
        self.open_link.assert_not_called()

    def ring_phone_for(self, app):
        """Wait until the app could have rung the phone, and return the rings."""
        wait_until(self.kdeconnect.rings, timeout=0.3)
        return self.kdeconnect.rings()

    def test_phone_rings_only_if_nobody_reacts(self):
        self.patch("phone.RING_AFTER_SECONDS", 0.1)
        self.config = replace(self.config, phone=PhoneSettings(True, "phone-1"))
        app = self.start_app(meeting_starting_in(5))
        self.click(app._window, "Got it")
        self.assertEqual(self.ring_phone_for(app), [])

        self.store.save_handled({})
        app = self.start_app(meeting_starting_in(5))
        self.assertEqual(self.ring_phone_for(app), ["phone-1"])

    def test_phone_does_not_ring_if_turned_off_or_for_a_test_alarm(self):
        self.patch("phone.RING_AFTER_SECONDS", 0.05)
        self.config = replace(self.config, phone=PhoneSettings(False, "phone-1"))
        app = self.start_app(meeting_starting_in(5))
        self.assertEqual(self.ring_phone_for(app), [])

        self.click(app._window, "Got it")
        self.patch("app.save_config")
        turned_on = replace(self.config, phone=PhoneSettings(True, "phone-1"))
        app._settings.config_changed.emit(turned_on)
        app._start_test_alarm()
        self.assertTrue(app._window.isVisible())
        self.assertEqual(self.ring_phone_for(app), [])

    def test_phone_can_be_turned_on_while_an_alarm_is_open(self):
        self.patch("phone.RING_AFTER_SECONDS", 0.05)
        self.patch("app.save_config")
        app = self.start_app(meeting_starting_in(5))
        self.assertEqual(self.ring_phone_for(app), [])
        turned_on = replace(self.config, phone=PhoneSettings(True, "phone-1"))
        app._settings.config_changed.emit(turned_on)
        self.assertEqual(self.ring_phone_for(app), ["phone-1"])

    def test_failed_phone_is_shown_in_the_alarm_window(self):
        self.patch("phone.RING_AFTER_SECONDS", 0.05)
        self.kdeconnect.can_ring = False
        self.config = replace(self.config, phone=PhoneSettings(True, "phone-1"))
        app = self.start_app(meeting_starting_in(5))
        warning = app._window._warning
        self.assertTrue(wait_until(lambda: "could not be rung" in warning.text()))
        self.assertIn("Speakers are muted.", warning.text())

    def test_phone_can_be_tested_from_the_settings(self):
        self.config = replace(self.config, phone=PhoneSettings(False, "phone-1"))
        app = self.start_app(meeting_starting_in(5))
        app._settings.show()
        qt_app.processEvents()
        app._settings._phone_test_button.click()
        self.assertEqual(self.kdeconnect.rings(), ["phone-1"])
        note = app._settings._phone_note
        self.assertTrue(wait_until(lambda: "should ring now" in note.text()))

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

    def test_stopping_silences_and_closes_everything(self):
        app = self.start_app(meeting_starting_in(5))
        app._settings.show()
        sound = self.sound_class.return_value
        sound.stop.reset_mock()
        with patch.object(app._calendar, "stop") as stop_calendar:
            app.stop()
        sound.stop.assert_called()
        stop_calendar.assert_called_once()
        self.assertFalse(app._window.isVisible())
        self.assertFalse(app._settings.isVisible())

    def test_unfinished_setting_does_not_start_the_alarm_again_while_quitting(self):
        self.patch("app.save_config")
        app = self.start_app(meeting_starting_in(5))
        app._settings.show()
        _, minutes = app._settings._stage_inputs[0]
        minutes.lineEdit().setText("45")
        sound = self.sound_class.return_value
        sound.reset_mock()
        # The offscreen platform does not move the focus, which is what applies it.
        with patch.object(app._settings, "hide", side_effect=minutes.interpretText):
            app.stop()
        self.assertEqual(app._config.stages[0].minutes_before, 45)
        self.assertEqual(sound.mock_calls[-1], call.stop())
        self.assertFalse(app._window.isVisible())
        self.assertFalse(app._tray._icon.isVisible())

    def test_app_starts_runs_and_stops(self):
        create_qt_app = self.patch("app.create_qt_app")
        create_qt_app.return_value.exec.return_value = 3
        app_class = self.patch("app.AlarmApp")
        self.assertEqual(run_app(self.config, self.store), 3)
        app_class.assert_called_once_with(self.config, self.store)
        self.assertEqual(app_class.return_value.mock_calls, [call.start(), call.stop()])

    def test_quit_in_the_tray_menu(self):
        quit_app = self.patch("app.quit_soon")
        app = self.start_app(meeting_starting_in(5))
        app._tray.quit_requested.emit()
        quit_app.assert_called_once()

    def test_output_is_checked_at_the_start(self):
        self.pipewire.disconnect()
        app = self.start_app(meeting_starting_in(5))
        self.assertIn("sound", app._problems)

    def test_output_is_checked_regularly(self):
        self.patch("app.OUTPUT_CHECK_INTERVAL_MS", 10)
        self.pipewire.disconnect()
        app = self.start_app(meeting_starting_in(5))
        self.assertTrue(wait_until(lambda: "sound" in app._problems))
        self.pipewire.connect()
        self.assertTrue(wait_until(lambda: "sound" not in app._problems))

    def test_output_is_checked_when_the_settings_change(self):
        self.patch("app.save_config")
        app = self.start_app(meeting_starting_in(5))
        self.assertNotIn("sound", app._problems)
        app._settings.config_changed.emit(Config(Path("x"), sound_output="other"))
        self.assertIn("sound", app._problems)


class ExampleAlarmTest(unittest.TestCase):
    def test_start_fits_the_alarm(self):
        config = Config(Path("server.py"))
        for stage_index, minutes in enumerate((10, 2, 0, -2)):
            alarm = example_alarm(config, stage_index)
            with self.subTest(stage_index=stage_index):
                expected = alarm.rings_at + timedelta(minutes=minutes)
                self.assertEqual(alarm.meeting.start, expected)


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


if __name__ == "__main__":
    unittest.main()
