# SPDX-License-Identifier: MIT
"""Decides which alarms should be ringing at a given moment."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import DEFAULT_STAGES, LastAlarm, Stage
from .meeting import Meeting
from .rules import Choices, Status, decide

# Lets events without a duration ring at their start too.
SHORTEST_MEETING = timedelta(minutes=1)
# The last alarm counts as one more stage after the others.
LAST_ALARM_INDEX = len(DEFAULT_STAGES)


@dataclass(frozen=True)
class Alarm:
    """One stage of one meeting."""

    meeting: Meeting
    stage_index: int
    rings_at: datetime

    @property
    def is_last(self) -> bool:
        """Whether this is the alarm for a meeting that started without the user."""
        return self.stage_index == LAST_ALARM_INDEX


@dataclass(frozen=True)
class Handled:
    """How far the user has dealt with a meeting's alarms."""

    # A moved meeting has a different start, which makes its alarms ring again.
    meeting_start: datetime
    until: datetime
    # Whether the user clicked "Join" early. The alarm at the start then only rings if
    # there is no call, because the user may have left again.
    joined_early: bool = False


def due_alarms(
    meetings: Sequence[Meeting],
    choices: Choices,
    stages: Sequence[Stage],
    last_alarm: LastAlarm,
    handled: Mapping[str, Handled],
    now: datetime,
    in_call: bool,
) -> list[Alarm]:
    """Return the alarms that wait for a reaction, the most urgent one first."""
    alarms = []
    for meeting in meetings:
        end = max(meeting.end, meeting.start + SHORTEST_MEETING)
        if now >= end or decide(meeting, choices).status is not Status.RINGS:
            continue
        reaction = handled.get(meeting.id)
        if in_call and reaction and reaction.joined_early:
            continue
        alarms_of_meeting = _stage_alarms(meeting, stages)
        # Without a link the meeting is probably in a room, where nobody joins a call.
        if last_alarm.enabled and meeting.join_url and not in_call:
            alarms_of_meeting.append(_alarm_after_start(meeting, last_alarm))
        alarm = _latest_alarm(alarms_of_meeting, now)
        if alarm and not _is_handled(alarm, reaction):
            alarms.append(alarm)
    return sorted(alarms, key=lambda alarm: alarm.meeting.start)


def _stage_alarms(meeting: Meeting, stages: Sequence[Stage]) -> list[Alarm]:
    return [
        Alarm(meeting, index, meeting.start - timedelta(minutes=stage.minutes_before))
        for index, stage in enumerate(stages)
        if stage.enabled
    ]


def _alarm_after_start(meeting: Meeting, last_alarm: LastAlarm) -> Alarm:
    rings_at = meeting.start + timedelta(minutes=last_alarm.minutes_after)
    return Alarm(meeting, LAST_ALARM_INDEX, rings_at)


def _latest_alarm(alarms: Sequence[Alarm], now: datetime) -> Alarm | None:
    # Only the latest stage counts, so it replaces an earlier one that is still open,
    # and a meeting that was added late does not ring once for every missed stage.
    passed = [alarm for alarm in alarms if alarm.rings_at <= now]
    return max(
        passed, key=lambda alarm: (alarm.rings_at, alarm.stage_index), default=None
    )


def _is_handled(alarm: Alarm, handled: Handled | None) -> bool:
    return (
        handled is not None
        and handled.meeting_start == alarm.meeting.start
        and handled.until >= alarm.rings_at
    )
