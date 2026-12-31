# SPDX-License-Identifier: MIT
import json
import unittest
from datetime import timedelta

from meeting_alarm.browsers import BROWSERS
from meeting_alarm.calls import CallDetector, is_in_call
from meeting_alarm.pipewire import PipeWireError

from .examples import NOW
from .pipewire import FakePipeWire, sink, stream


class IsInCallTest(unittest.TestCase):
    def setUp(self):
        self.pipewire = FakePipeWire(self)

    def test_only_a_microphone_used_by_edge_is_a_call(self):
        cases = {
            "Edge records": ([stream("msedge")], True),
            "Edge plays": ([stream("msedge", "Stream/Output/Audio")], False),
            "other program records": ([stream("other")], False),
            "nothing runs": ([], False),
        }
        for name, (streams, expected) in cases.items():
            self.pipewire.set_objects([{"id": 1}, sink(4, "speakers"), *streams])
            with self.subTest(name):
                self.assertEqual(is_in_call(BROWSERS["Edge"]), expected)

    def test_only_the_chosen_browser_counts(self):
        processes = {"Edge": "msedge", "Chrome": "chrome", "Firefox": "firefox"}
        for used, process in processes.items():
            self.pipewire.set_objects([stream(process)])
            for chosen in processes:
                with self.subTest(used=used, chosen=chosen):
                    self.assertEqual(is_in_call(BROWSERS[chosen]), used == chosen)

    def test_microphone_that_was_closed_during_the_check_is_no_call(self):
        first = json.dumps([stream("msedge")])
        closed = json.dumps([{"id": 7, "info": None}])
        self.pipewire.add_command("pw-dump", f"echo '{first}'; echo '{closed}'")
        self.assertFalse(is_in_call(BROWSERS["Edge"]))

    def test_unusual_objects_are_ignored(self):
        self.pipewire.set_objects([{"info": [1]}, {"info": {"props": [1]}}])
        self.assertFalse(is_in_call(BROWSERS["Edge"]))

    def test_failure_is_reported(self):
        for script in ("exit 1", "echo '{'", "echo '{}'", "echo '[1]'"):
            self.pipewire.add_command("pw-dump", script)
            with self.subTest(script=script), self.assertRaises(PipeWireError):
                is_in_call(BROWSERS["Edge"])


UNKNOWN = "joined at an unknown time"


class CallDetectorTest(unittest.TestCase):
    def setUp(self):
        self.pipewire = FakePipeWire(self)
        self.detector = CallDetector(BROWSERS["Edge"])

    def check(self, second, in_call):
        """Check at a second of the test.

        Returns the second of joining or UNKNOWN, or None if there is no call.
        """
        if in_call is None:
            self.pipewire.add_command("pw-dump", "exit 1")
        else:
            self.pipewire.set_objects([stream("msedge")] if in_call else [])
        call = self.detector.check(NOW + timedelta(seconds=second))
        if call is None:
            return None
        return (call.joined_at - NOW).total_seconds() if call.joined_at else UNKNOWN

    def test_follows_a_call(self):
        self.assertIsNone(self.check(0, False))
        self.assertEqual(self.check(1, True), 1)
        self.assertEqual(self.check(2, True), 1)
        self.assertEqual(self.check(5, False), 1, "could be an interruption")
        self.assertIsNone(self.check(5.1, False))

    def test_start_of_a_call_that_was_already_running_is_unknown(self):
        self.assertEqual(self.check(0, True), UNKNOWN)
        self.assertEqual(self.check(1, True), UNKNOWN)

    def test_short_interruption_is_still_the_same_call(self):
        self.check(0, True)
        for second, in_call in ((1, False), (2, None), (3, True)):
            self.assertEqual(self.check(second, in_call), UNKNOWN)

    def test_next_call_after_leaving_the_previous_one(self):
        self.check(0, True)
        for second in range(1, 5):
            self.check(second, False)
        self.assertEqual(self.check(5, True), 5)

    def test_running_call_never_looks_new_after_a_gap(self):
        for gap in (2, 3, 3.5, 4, 5, 6, 3600):
            self.detector = CallDetector(BROWSERS["Edge"])
            self.check(0, True)
            with self.subTest(gap=gap):
                self.assertEqual(self.check(gap, True), UNKNOWN)
                self.assertEqual(self.check(gap + 1, True), UNKNOWN)

    def test_running_call_never_looks_new_after_failed_checks(self):
        self.check(0, True)
        for second in (1, 2, 3):
            self.check(second, None)
        self.assertEqual(self.check(4, True), UNKNOWN)

    def test_failed_checks_are_not_a_call(self):
        self.assertIsNone(self.check(0, None))
        self.check(1, True)
        self.assertIsNone(self.check(5, None))


if __name__ == "__main__":
    unittest.main()
