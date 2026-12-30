# SPDX-License-Identifier: MIT
"""Invented data for the tests. Never use real meetings here."""

from datetime import UTC, datetime, timedelta
from typing import Any

from meeting_alarm.meeting import Meeting

NOW = datetime(2030, 1, 7, 8, 0, tzinfo=UTC)


def example_meeting(**changes: Any) -> Meeting:
    """Return a meeting that rings by default, with the given changes."""
    values = {
        "id": "event-1",
        "title": "Example meeting",
        "start": NOW + timedelta(hours=1),
        "end": NOW + timedelta(hours=2),
        "show_as": "busy",
        "response": "accepted",
        "all_day": False,
        "cancelled": False,
        "series_id": None,
        "join_url": None,
    }
    return Meeting(**{**values, **changes})
