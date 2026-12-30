# SPDX-License-Identifier: MIT
import unittest
from datetime import timedelta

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
                self.assertEqual(is_in_call(), expected)

    def test_unusual_objects_are_ignored(self):
        self.pipewire.set_objects([{"info": [1]}, {"info": {"props": [1]}}])
        self.assertFalse(is_in_call())

    def test_failure_is_reported(self):
        for script in ("exit 1", "echo '{'", "echo '{}'", "echo '[1]'"):
            self.pipewire.add_command("pw-dump", script)
            with self.subTest(script=script), self.assertRaises(PipeWireError):
                is_in_call()


class CallDetectorTest(unittest.TestCase):
    def setUp(self):
        self.pipewire = FakePipeWire(self)
        self.detector = CallDetector()

    def check(self, second, in_call):
        """Check at a second of the test, and return the second of joining or None."""
        self.pipewire.set_objects([stream("msedge")] if in_call else [])
        joined_at = self.detector.joined_at(NOW + timedelta(seconds=second))
        return joined_at and (joined_at - NOW).total_seconds()

    def test_remembers_when_a_call_was_joined(self):
        self.assertIsNone(self.check(0, False))
        self.assertEqual(self.check(1, True), 1)
        self.assertEqual(self.check(2, True), 1)
        self.assertIsNone(self.check(3, False))

    def test_start_of_a_call_that_was_already_running_is_unknown(self):
        self.assertIsNone(self.check(0, True))
        self.assertIsNone(self.check(1, True))

    def test_short_interruption_is_still_the_same_call(self):
        self.check(0, True)
        self.check(1, False)
        self.check(2, False)
        self.assertIsNone(self.check(3, True))

    def test_next_call_after_leaving_the_previous_one(self):
        self.check(0, True)
        for second in range(1, 5):
            self.check(second, False)
        self.assertEqual(self.check(5, True), 5)

    def test_start_is_unknown_after_a_time_without_checks(self):
        self.check(0, False)
        self.assertIsNone(self.check(60, True))
        self.assertIsNone(self.check(61, True))

    def test_running_call_never_looks_new_after_a_gap(self):
        for gap in (2, 3, 3.5, 4, 5, 6, 3600):
            self.detector = CallDetector()
            self.check(0, True)
            with self.subTest(gap=gap):
                self.assertIsNone(self.check(gap, True))
                self.assertIsNone(self.check(gap + 1, True))

    def test_running_call_never_looks_new_after_failed_checks(self):
        self.check(0, True)
        working = (self.pipewire.commands / "pw-dump").read_text()
        self.pipewire.add_command("pw-dump", "exit 1")
        for second in (1, 2, 3):
            self.assertIsNone(self.detector.joined_at(NOW + timedelta(seconds=second)))
        (self.pipewire.commands / "pw-dump").write_text(working)
        self.assertIsNone(self.check(4, True))

    def test_failed_check_changes_nothing(self):
        self.check(0, False)
        self.check(1, True)
        self.pipewire.add_command("pw-dump", "exit 1")
        self.assertIsNone(self.detector.joined_at(NOW + timedelta(seconds=2)))
        self.assertEqual(self.check(3, True), 1)


if __name__ == "__main__":
    unittest.main()
