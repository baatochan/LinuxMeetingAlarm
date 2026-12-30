# SPDX-License-Identifier: MIT
"""Sums up the state of the app for the tray icon."""

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
from enum import Enum

from .config import Stage
from .display import day_name, local_day
from .meeting import Meeting
from .rules import Choices, Status, decide

ALARMS_OFF_TEXT = "All alarms are turned off, so no meeting will ring."
SOON = timedelta(minutes=15)
# Several failed attempts in a row, so a short network problem is not reported.
CALENDAR_IS_OLD_AFTER = timedelta(minutes=10)


class TrayState(Enum):
    """What the tray icon tells at a glance."""

    NORMAL = "normal"
    SOON = "soon"
    ALARMS_OFF = "alarms off"
    PROBLEM = "problem"


def next_ringing_meeting(
    meetings: Iterable[Meeting], choices: Choices, now: datetime
) -> Meeting | None:
    """Return the first meeting that will ring and has not started yet."""
    coming = [
        meeting
        for meeting in meetings
        if meeting.start > now and decide(meeting, choices).status is Status.RINGS
    ]
    return min(coming, key=lambda meeting: meeting.start, default=None)


def tray_state(
    next_meeting: Meeting | None,
    stages: Sequence[Stage],
    problems: Sequence[str],
    now: datetime,
) -> TrayState:
    """Return the most important thing that the user should know."""
    if not any(stage.enabled for stage in stages):
        return TrayState.ALARMS_OFF
    if problems:
        return TrayState.PROBLEM
    if next_meeting and next_meeting.start - now <= SOON:
        return TrayState.SOON
    return TrayState.NORMAL


def tray_text(
    state: TrayState,
    next_meeting: Meeting | None,
    problems: Sequence[str],
    now: datetime,
) -> str:
    """Return the text that explains the tray icon."""
    if state is TrayState.ALARMS_OFF:
        text = ALARMS_OFF_TEXT
    elif next_meeting:
        day = day_name(local_day(next_meeting), now.astimezone().date())
        start = next_meeting.start.astimezone()
        text = f"{day} {start:%H:%M}: {next_meeting.title}"
    else:
        text = "No meetings will ring in the next 7 days"
    return "\n".join([text, *problems])


def calendar_problem(
    read_at: datetime | None, error: str | None, now: datetime
) -> str | None:
    """Explain that the meetings may be outdated, or return None if they are not."""
    if read_at is None:
        problem = "The calendar has not been read yet."
    elif now - read_at > CALENDAR_IS_OLD_AFTER:
        local = read_at.astimezone()
        day = day_name(local.date(), now.astimezone().date())
        problem = f"The calendar was last read: {day} {local:%H:%M}."
    else:
        return None
    return f"{problem} {error}" if error else problem
