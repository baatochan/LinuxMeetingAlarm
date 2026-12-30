# SPDX-License-Identifier: MIT
"""Turns meeting dates and times into text for the user."""

from collections.abc import Iterable
from datetime import date, timedelta
from itertools import groupby

from .meeting import Meeting


def local_day(meeting: Meeting) -> date:
    """Return the day on which the meeting starts for the user."""
    # All-day events are dates stored as midnight UTC. Converting them to local time
    # would move them to the previous day west of UTC.
    if meeting.all_day:
        return meeting.start.date()
    return meeting.start.astimezone().date()


def group_by_day(meetings: Iterable[Meeting]) -> list[tuple[date, list[Meeting]]]:
    """Return each day that has meetings, together with its meetings."""
    by_day = groupby(sorted(meetings, key=local_day), key=local_day)
    return [(day, list(day_meetings)) for day, day_meetings in by_day]


def time_range(meeting: Meeting) -> str:
    """Return the local start and end time."""
    if meeting.all_day:
        return "all day"
    return f"{meeting.start.astimezone():%H:%M}-{meeting.end.astimezone():%H:%M}"


def day_name(day: date, today: date) -> str:
    """Return the day in words, relative to today if it is close."""
    if day == today:
        return "Today"
    if day == today + timedelta(days=1):
        return "Tomorrow"
    return f"{day:%A} {day.day} {day:%B}"
