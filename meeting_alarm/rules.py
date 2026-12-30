# SPDX-License-Identifier: MIT
"""Decides whether a meeting rings, and why."""

from dataclasses import dataclass, field
from enum import Enum

from .meeting import Meeting


class EventChoice(Enum):
    """What the user chose for one event or occurrence."""

    SKIP = "skip"
    ALWAYS_RING = "always_ring"


@dataclass
class Choices:
    """Everything the user chose, by event ID and series ID."""

    events: dict[str, EventChoice] = field(default_factory=dict)
    muted_series: set[str] = field(default_factory=set)


class Status(Enum):
    """What the app does for a meeting, as shown to the user."""

    RINGS = "Rings"
    SKIPPED = "Skipped"
    MUTED = "Muted"
    SILENT = "Silent"


@dataclass(frozen=True)
class Decision:
    """A meeting's status and the reason for it."""

    status: Status
    reason: str


def decide(meeting: Meeting, choices: Choices) -> Decision:
    """Apply the rules from SPEC.md, highest priority first."""
    # Checked before the user's choices, because "always ring" makes no sense for a
    # meeting that will not happen or has no start time.
    if meeting.cancelled:
        return Decision(Status.SILENT, "cancelled")
    if meeting.all_day:
        return Decision(Status.SILENT, "all day")

    event_choice = choices.events.get(meeting.id)
    if event_choice is EventChoice.SKIP:
        return Decision(Status.SKIPPED, "skipped by you")
    if event_choice is EventChoice.ALWAYS_RING:
        return Decision(Status.RINGS, "always ring")
    if meeting.series_id in choices.muted_series:
        return Decision(Status.MUTED, "series muted by you")

    if meeting.response == "declined":
        return Decision(Status.SILENT, "declined")
    if meeting.show_as in ("busy", "tentative"):
        return Decision(Status.RINGS, meeting.show_as)
    return Decision(Status.SILENT, meeting.show_as)
