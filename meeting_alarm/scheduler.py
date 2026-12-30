# SPDX-License-Identifier: MIT
"""Decides which alarms should be ringing at a given moment."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import Stage
from .meeting import Meeting
from .rules import Choices, Status, decide

# Lets events without a duration ring at their start too.
SHORTEST_MEETING = timedelta(minutes=1)


@dataclass(frozen=True)
class Alarm:
    """One stage of one meeting."""

    meeting: Meeting
    stage_index: int
    rings_at: datetime


@dataclass(frozen=True)
class Handled:
    """How far the user has dealt with a meeting's alarms."""

    # A moved meeting has a different start, which makes its alarms ring again.
    meeting_start: datetime
    until: datetime


def due_alarms(
    meetings: Sequence[Meeting],
    choices: Choices,
    stages: Sequence[Stage],
    handled: Mapping[str, Handled],
    now: datetime,
) -> list[Alarm]:
    """Return the alarms that wait for a reaction, the most urgent one first."""
    alarms = []
    for meeting in meetings:
        end = max(meeting.end, meeting.start + SHORTEST_MEETING)
        if now >= end or decide(meeting, choices).status is not Status.RINGS:
            continue
        alarm = _latest_alarm(meeting, stages, now)
        if alarm and not _is_handled(alarm, handled.get(meeting.id)):
            alarms.append(alarm)
    return sorted(alarms, key=lambda alarm: alarm.meeting.start)


def _latest_alarm(
    meeting: Meeting, stages: Sequence[Stage], now: datetime
) -> Alarm | None:
    # Only the latest stage counts, so it replaces an earlier one that is still open,
    # and a meeting that was added late does not ring once for every missed stage.
    alarms = [
        Alarm(meeting, index, meeting.start - timedelta(minutes=stage.minutes_before))
        for index, stage in enumerate(stages)
        if stage.enabled
    ]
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
