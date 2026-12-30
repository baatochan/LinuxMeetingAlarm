# SPDX-License-Identifier: MIT
import unittest

from meeting_alarm.rules import Choices, EventChoice, Status, decide

from .examples import example_meeting


class DefaultRuleTest(unittest.TestCase):
    def assert_status(self, expected, **changes):
        decision = decide(example_meeting(**changes), Choices())
        self.assertEqual(decision.status, expected)

    def test_busy_and_tentative_ring(self):
        self.assert_status(Status.RINGS, show_as="busy")
        self.assert_status(Status.RINGS, show_as="tentative")

    def test_any_other_show_as_is_silent(self):
        for show_as in ("free", "oof", "workingElsewhere", "unknown"):
            with self.subTest(show_as=show_as):
                self.assert_status(Status.SILENT, show_as=show_as)

    def test_declined_cancelled_and_all_day_are_silent(self):
        self.assert_status(Status.SILENT, response="declined")
        self.assert_status(Status.SILENT, cancelled=True)
        self.assert_status(Status.SILENT, all_day=True)


class SkipTest(unittest.TestCase):
    choices = Choices(
        events={"event-1": EventChoice.SKIP}, muted_series={"muted-series"}
    )

    def test_skip_beats_the_default(self):
        decision = decide(example_meeting(), self.choices)
        self.assertEqual(decision.status, Status.SKIPPED)

    def test_skip_beats_a_muted_series(self):
        decision = decide(example_meeting(series_id="muted-series"), self.choices)
        self.assertEqual(decision.status, Status.SKIPPED)

    def test_other_occurrences_still_ring(self):
        first = example_meeting(id="event-1", series_id="series-1")
        second = example_meeting(id="event-2", series_id="series-1")
        self.assertEqual(decide(first, self.choices).status, Status.SKIPPED)
        self.assertEqual(decide(second, self.choices).status, Status.RINGS)


class MuteSeriesTest(unittest.TestCase):
    choices = Choices(muted_series={"muted-series"})

    def test_muted_series_beats_the_default(self):
        decision = decide(example_meeting(series_id="muted-series"), self.choices)
        self.assertEqual(decision.status, Status.MUTED)

    def test_other_meetings_still_ring(self):
        for series_id in ("other-series", None):
            with self.subTest(series_id=series_id):
                decision = decide(example_meeting(series_id=series_id), self.choices)
                self.assertEqual(decision.status, Status.RINGS)


class AlwaysRingTest(unittest.TestCase):
    choices = Choices(
        events={"event-1": EventChoice.ALWAYS_RING}, muted_series={"muted-series"}
    )

    def assert_status(self, expected, **changes):
        decision = decide(example_meeting(**changes), self.choices)
        self.assertEqual(decision.status, expected)

    def test_always_ring_beats_a_muted_series(self):
        self.assert_status(Status.RINGS, series_id="muted-series")

    def test_always_ring_beats_the_default(self):
        self.assert_status(Status.RINGS, show_as="free")
        self.assert_status(Status.RINGS, response="declined")

    def test_cancelled_and_all_day_stay_silent(self):
        self.assert_status(Status.SILENT, cancelled=True)
        self.assert_status(Status.SILENT, all_day=True)


if __name__ == "__main__":
    unittest.main()
