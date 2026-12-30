# SPDX-License-Identifier: MIT
import unittest
from datetime import date, timedelta

from meeting_alarm.config import DEFAULT_STAGES, Stage
from meeting_alarm.display import day_name
from meeting_alarm.rules import Choices, EventChoice
from meeting_alarm.summary import (
    ALARMS_OFF_TEXT,
    TrayState,
    calendar_problem,
    next_ringing_meeting,
    tray_state,
    tray_text,
)

from .examples import NOW, example_meeting

ALL_OFF = (Stage(False, 10), Stage(False, 2), Stage(False, 0))


def meeting_in(minutes, **changes):
    return example_meeting(start=NOW + timedelta(minutes=minutes), **changes)


class DayNameTest(unittest.TestCase):
    def test_names(self):
        today = date(2030, 1, 31)
        expected = {
            today: "Today",
            date(2030, 2, 1): "Tomorrow",
            date(2030, 2, 2): "Saturday 2 February",
            date(2030, 1, 30): "Wednesday 30 January",
        }
        for day, name in expected.items():
            with self.subTest(day=day):
                self.assertEqual(day_name(day, today), name)


class NextMeetingTest(unittest.TestCase):
    def test_first_meeting_that_rings_and_has_not_started(self):
        meetings = [
            meeting_in(90, id="later"),
            meeting_in(60, id="next"),
            meeting_in(30, id="skipped"),
            meeting_in(20, id="free", show_as="free"),
            meeting_in(0, id="started"),
        ]
        choices = Choices(events={"skipped": EventChoice.SKIP})
        self.assertEqual(next_ringing_meeting(meetings, choices, NOW).id, "next")

    def test_nothing_rings(self):
        self.assertIsNone(next_ringing_meeting([], Choices(), NOW))


class TrayStateTest(unittest.TestCase):
    def test_most_important_state_wins(self):
        soon, later = meeting_in(15), meeting_in(16)
        cases = [
            (soon, ALL_OFF, ["problem"], TrayState.ALARMS_OFF),
            (soon, DEFAULT_STAGES, ["problem"], TrayState.PROBLEM),
            (soon, DEFAULT_STAGES, [], TrayState.SOON),
            (later, DEFAULT_STAGES, [], TrayState.NORMAL),
            (None, DEFAULT_STAGES, [], TrayState.NORMAL),
        ]
        for meeting, stages, problems, expected in cases:
            with self.subTest(expected=expected):
                state = tray_state(meeting, stages, problems, NOW)
                self.assertEqual(state, expected)


class TrayTextTest(unittest.TestCase):
    def test_next_meeting_and_problems(self):
        meeting = meeting_in(60)
        text = tray_text(TrayState.PROBLEM, meeting, ["First.", "Second."], NOW)
        start = meeting.start.astimezone()
        self.assertEqual(text, f"Today {start:%H:%M}: Example meeting\nFirst.\nSecond.")

    def test_no_meetings(self):
        text = tray_text(TrayState.NORMAL, None, [], NOW)
        self.assertEqual(text, "No meetings will ring in the next 7 days")

    def test_alarms_off(self):
        text = tray_text(TrayState.ALARMS_OFF, meeting_in(60), ["Problem."], NOW)
        self.assertEqual(text, f"{ALARMS_OFF_TEXT}\nProblem.")


class CalendarProblemTest(unittest.TestCase):
    def test_only_an_old_calendar_is_a_problem(self):
        recent = NOW - timedelta(minutes=10)
        self.assertIsNone(calendar_problem(recent, "offline", NOW))
        old = NOW - timedelta(minutes=11)
        problem = calendar_problem(old, None, NOW)
        self.assertIn(f"{old.astimezone():%H:%M}", problem)

    def test_reason_is_included(self):
        self.assertTrue(calendar_problem(None, "Offline.", NOW).endswith(" Offline."))


if __name__ == "__main__":
    unittest.main()
