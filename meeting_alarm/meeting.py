# SPDX-License-Identifier: MIT
"""The meeting data shared by the rest of the app."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Meeting:
    """One calendar event, or one occurrence of a recurring event."""

    id: str
    title: str
    start: datetime
    end: datetime
    show_as: str
    response: str
    all_day: bool
    cancelled: bool
    series_id: str | None
    join_url: str | None
