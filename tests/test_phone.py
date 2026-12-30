# SPDX-License-Identifier: MIT
import unittest
from dataclasses import replace
from unittest.mock import patch

from PyQt5.QtCore import QEvent

from meeting_alarm.phone import Phone, PhoneError, PhoneRinger, list_phones
from meeting_alarm.scheduler import Alarm

from .examples import NOW, example_meeting
from .kdeconnect import FakeKdeConnect
from .qt import qt_app

ALARM = Alarm(example_meeting(), stage_index=0, rings_at=NOW)


class ListPhonesTest(unittest.TestCase):
    def setUp(self):
        self.kdeconnect = FakeKdeConnect(self)

    def test_lists_reachable_and_other_phones_by_name(self):
        self.kdeconnect.phones = {"1": ("Second", True), "2": ("First", False)}
        self.assertEqual(
            list_phones(), [Phone("2", "First", False), Phone("1", "Second", True)]
        )

    def test_missing_kde_connect_is_reported(self):
        self.kdeconnect.running = False
        with self.assertRaises(PhoneError):
            list_phones()


class PhoneRingerTest(unittest.TestCase):
    def setUp(self):
        self.kdeconnect = FakeKdeConnect(self)
        clock = patch("meeting_alarm.phone.time")
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.ringer = PhoneRinger("phone-1")
        self.results = []
        self.ringer.finished.connect(self.results.append)

    def follow(self, second, alarm=ALARM):
        """Follow an alarm at a second of the test, and return the number of rings."""
        self.clock.monotonic.return_value = second
        self.ringer.follow(alarm)
        qt_app.processEvents()
        return len(self.kdeconnect.rings())

    def test_rings_once_after_30_seconds_and_sends_the_title(self):
        rings = [self.follow(second) for second in (0, 29, 30, 31, 3600)]
        self.assertEqual(rings, [0, 0, 1, 1, 1])
        start = ALARM.meeting.start.astimezone()
        self.assertEqual(
            self.kdeconnect.sent,
            [
                ("phone-1", "sendPing", [f"{start:%H:%M} Example meeting"]),
                ("phone-1", "ring", []),
            ],
        )
        self.assertIsNone(self.ringer.problem)

    def test_reaction_in_time_prevents_the_ringing(self):
        self.follow(0)
        self.follow(29, None)
        self.assertEqual(self.follow(60, None), 0)

    def test_every_new_alarm_waits_and_rings_again(self):
        self.follow(0)
        self.follow(30)
        next_stage = replace(ALARM, stage_index=1)
        self.assertEqual(self.follow(100, next_stage), 1)
        self.assertEqual(self.follow(129, next_stage), 1)
        self.assertEqual(self.follow(130, next_stage), 2)

    def test_new_title_does_not_ring_again(self):
        self.follow(0)
        self.follow(30)
        renamed = replace(ALARM, meeting=example_meeting(title="Renamed"))
        self.follow(31, renamed)
        self.assertEqual(self.follow(100, renamed), 1)

    def test_does_not_ring_if_turned_off(self):
        self.ringer.device_id = None
        self.follow(0)
        self.assertEqual(self.follow(60), 0)

    def test_failure_is_shown_and_tried_again(self):
        self.kdeconnect.can_ring = False
        self.follow(0)
        self.assertEqual(self.follow(30), 1)
        self.assertIn("could not be rung", self.ringer.problem)
        self.assertEqual(self.follow(59), 1)
        self.kdeconnect.can_ring = True
        self.assertEqual(self.follow(60), 2)
        self.assertIsNone(self.ringer.problem)
        self.assertEqual(self.follow(120), 2)

    def test_problem_disappears_with_its_alarm(self):
        self.kdeconnect.can_ring = False
        self.follow(0)
        self.follow(30)
        self.follow(31, replace(ALARM, stage_index=1))
        self.assertIsNone(self.ringer.problem)

    def test_late_failure_does_not_affect_the_next_alarm(self):
        self.kdeconnect.can_ring = False
        self.follow(0)
        self.clock.monotonic.return_value = 30
        self.ringer.follow(ALARM)
        self.ringer.follow(replace(ALARM, stage_index=1))
        qt_app.processEvents()
        self.assertIsNone(self.ringer.problem)

    def test_alarm_that_comes_back_does_not_ring_again(self):
        self.follow(0)
        self.assertEqual(self.follow(30), 1)
        more_urgent = replace(ALARM, meeting=example_meeting(id="urgent"))
        self.follow(40, more_urgent)
        self.follow(50)
        self.assertEqual(self.follow(100), 1)

    def test_failed_test_does_not_affect_an_alarm(self):
        for alarm in (ALARM, None):
            self.kdeconnect.can_ring = True
            self.follow(0, alarm)
            rings = self.follow(30, alarm)
            self.kdeconnect.can_ring = False
            self.ringer.ring("phone-1", "Test")
            with self.subTest(alarm=alarm):
                self.assertEqual(self.follow(31, alarm), rings + 1)
                self.assertIsNone(self.ringer.problem)
                self.assertEqual(self.follow(100, alarm), rings + 1)

    def test_problem_disappears_when_ringing_is_turned_off(self):
        self.kdeconnect.can_ring = False
        self.follow(0)
        self.follow(30)
        self.assertIsNotNone(self.ringer.problem)
        self.ringer.device_id = None
        self.follow(31)
        self.assertIsNone(self.ringer.problem)

    def test_finished_calls_do_not_pile_up(self):
        for _ in range(5):
            self.ringer.ring("phone-1", "Example")
            qt_app.processEvents()
        qt_app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.ringer.children(), [])

    def test_ringing_reports_the_result(self):
        self.ringer.ring("phone-2", "Example")
        qt_app.processEvents()
        self.kdeconnect.can_ring = False
        self.ringer.ring("phone-2", "Example")
        qt_app.processEvents()
        self.assertEqual(self.kdeconnect.rings(), ["phone-2", "phone-2"])
        self.assertIsNone(self.results[0])
        self.assertIn("could not be rung", self.results[1])


if __name__ == "__main__":
    unittest.main()
