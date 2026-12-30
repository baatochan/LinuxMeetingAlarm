# SPDX-License-Identifier: MIT
import unittest
from datetime import timedelta

from meeting_alarm.config import DEFAULT_STAGES, LastAlarm, Stage
from meeting_alarm.rules import Choices, EventChoice
from meeting_alarm.scheduler import LAST_ALARM_INDEX, Handled, due_alarms

from .examples import example_meeting

MEETING = example_meeting()


def minutes(count):
    return timedelta(minutes=count)


class SchedulerTest(unittest.TestCase):
    def setUp(self):
        self.meetings = [MEETING]
        self.choices = Choices()
        self.stages = DEFAULT_STAGES
        self.last_alarm = LastAlarm(True, 2)
        self.handled = {}

    def due(self, minutes_after_start, in_call=False):
        """Return the due alarms at a time relative to the example meeting's start."""
        now = MEETING.start + minutes(minutes_after_start)
        return due_alarms(
            self.meetings,
            self.choices,
            self.stages,
            self.last_alarm,
            self.handled,
            now,
            in_call,
        )

    def due_stages(self, minutes_after_start, in_call=False):
        alarms = self.due(minutes_after_start, in_call)
        return [alarm.stage_index for alarm in alarms]

    def handle_current_alarm(self, minutes_after_start):
        [alarm] = self.due(minutes_after_start)
        self.handled[alarm.meeting.id] = Handled(alarm.meeting.start, alarm.rings_at)


class StageTest(SchedulerTest):
    def test_each_stage_rings_at_its_time_and_replaces_the_previous_one(self):
        expected = {-10.1: [], -10: [0], -2.1: [0], -2: [1], -0.1: [1], 0: [2]}
        for time, stages in expected.items():
            with self.subTest(minutes_after_start=time):
                self.assertEqual(self.due_stages(time), stages)

    def test_alarm_waits_for_a_reaction_until_the_meeting_ends(self):
        self.assertEqual(self.due_stages(59.9), [2])
        self.assertEqual(self.due_stages(60), [])

    def test_event_without_a_duration_rings_at_its_start(self):
        self.meetings = [example_meeting(end=MEETING.start)]
        self.assertEqual(self.due_stages(0), [2])
        self.assertEqual(self.due_stages(1), [])

    def test_stages_can_be_turned_off(self):
        self.stages = (Stage(True, 10), Stage(False, 2), Stage(True, 0))
        self.assertEqual(self.due_stages(-1), [0])
        self.assertEqual(self.due_stages(0), [2])

    def test_nothing_rings_if_all_stages_are_off(self):
        self.stages = tuple(Stage(False, stage.minutes_before) for stage in self.stages)
        self.choices.events[MEETING.id] = EventChoice.ALWAYS_RING
        self.assertEqual(self.due_stages(0), [])

    def test_stages_do_not_have_to_be_in_order(self):
        self.stages = (Stage(True, 0), Stage(True, 10), Stage(True, 2))
        self.assertEqual(self.due_stages(-5), [1])
        self.assertEqual(self.due_stages(-1), [2])
        self.assertEqual(self.due_stages(0), [0])

    def test_last_stage_wins_if_two_have_the_same_time(self):
        self.stages = (Stage(True, 5), Stage(True, 5), Stage(False, 0))
        self.assertEqual(self.due_stages(-5), [1])


class LastAlarmTest(SchedulerTest):
    def setUp(self):
        super().setUp()
        self.meetings = [example_meeting(join_url="https://example.com/join")]

    def test_rings_after_the_start_even_if_the_start_was_handled(self):
        self.handle_current_alarm(0)
        self.assertEqual(self.due_stages(1.9), [])
        self.assertEqual(self.due_stages(2), [LAST_ALARM_INDEX])
        self.assertTrue(self.due(2)[0].is_last)
        self.handle_current_alarm(2)
        self.assertEqual(self.due_stages(30), [])

    def test_replaces_an_alarm_that_is_still_open(self):
        self.assertEqual(self.due_stages(2), [LAST_ALARM_INDEX])

    def test_does_not_ring_during_a_call(self):
        self.assertEqual(self.due_stages(2, in_call=True), [2])
        self.handle_current_alarm(0)
        self.assertEqual(self.due_stages(2, in_call=True), [])

    def test_only_rings_for_meetings_with_a_link(self):
        self.meetings = [MEETING]
        self.handle_current_alarm(0)
        self.assertEqual(self.due_stages(2), [])

    def test_can_be_turned_off(self):
        self.last_alarm = LastAlarm(False, 2)
        self.handle_current_alarm(0)
        self.assertEqual(self.due_stages(2), [])

    def test_does_not_ring_if_the_meeting_has_already_ended(self):
        self.handle_current_alarm(0)
        for minutes_after in (59, 60):
            self.last_alarm = LastAlarm(True, minutes_after)
            expected = [LAST_ALARM_INDEX] if minutes_after < 60 else []
            with self.subTest(minutes_after=minutes_after):
                self.assertEqual(self.due_stages(minutes_after), expected)

    def test_can_be_the_only_alarm(self):
        self.stages = tuple(Stage(False, 0) for _ in DEFAULT_STAGES)
        self.last_alarm = LastAlarm(True, 5)
        self.assertEqual(self.due_stages(4.9), [])
        self.assertEqual(self.due_stages(5), [LAST_ALARM_INDEX])

    def test_skipped_meeting_stays_silent(self):
        self.choices.events[MEETING.id] = EventChoice.SKIP
        self.assertEqual(self.due_stages(2), [])


class HandledTest(SchedulerTest):
    def test_only_the_handled_stage_is_silenced(self):
        self.handle_current_alarm(-10)
        self.assertEqual(self.due_stages(-9), [])
        self.assertEqual(self.due_stages(-2), [1])

    def test_missed_stages_do_not_ring_after_a_later_one_was_handled(self):
        self.handle_current_alarm(-1)
        self.assertEqual(self.due_stages(-0.5), [])
        self.assertEqual(self.due_stages(0), [2])

    def test_all_stages_can_be_handled_at_once(self):
        self.handled[MEETING.id] = Handled(MEETING.start, until=MEETING.start)
        for time in (-10, -2, 0, 30):
            with self.subTest(minutes_after_start=time):
                self.assertEqual(self.due_stages(time), [])

    def test_moved_meeting_rings_again(self):
        self.handled[MEETING.id] = Handled(MEETING.start, until=MEETING.start)
        moved = example_meeting(
            start=MEETING.start + minutes(30), end=MEETING.end + minutes(30)
        )
        self.meetings = [moved]
        self.assertEqual(self.due_stages(10), [])
        self.assertEqual(self.due_stages(20), [0])

    def test_meeting_moved_earlier_rings_again(self):
        self.handled[MEETING.id] = Handled(MEETING.start, until=MEETING.start)
        self.meetings = [example_meeting(start=MEETING.start - minutes(30))]
        self.assertEqual(self.due_stages(-30), [2])

    def test_other_meetings_are_not_affected(self):
        self.handle_current_alarm(0)
        self.meetings = [MEETING, example_meeting(id="event-2")]
        self.assertEqual([a.meeting.id for a in self.due(0)], ["event-2"])


class MeetingChoiceTest(SchedulerTest):
    def test_only_meetings_that_ring_are_due(self):
        self.choices.events[MEETING.id] = EventChoice.SKIP
        self.meetings = [MEETING, example_meeting(id="free", show_as="free")]
        self.assertEqual(self.due(0), [])

    def test_meeting_that_starts_first_is_the_most_urgent(self):
        later = example_meeting(id="later", start=MEETING.start + minutes(5))
        self.meetings = [later, MEETING]
        self.assertEqual([a.meeting.id for a in self.due(0)], [MEETING.id, "later"])


if __name__ == "__main__":
    unittest.main()
