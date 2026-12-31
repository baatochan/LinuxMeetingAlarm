# SPDX-License-Identifier: MIT
"""Saves what the app has to remember between runs."""

import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import APP_DIR
from .json_file import write_json
from .meeting import Meeting
from .rules import Choices, EventChoice
from .scheduler import Handled


class StoreError(Exception):
    """A saved file could not be read or written."""


@dataclass(frozen=True)
class SavedCalendar:
    """The meetings from the last successful fetch."""

    fetched_at: datetime
    meetings: list[Meeting]


@dataclass(frozen=True)
class SavedVolume:
    """The volume to put back after an alarm, in percent."""

    output_name: str
    before_alarm: int
    during_alarm: int


def state_dir() -> Path:
    """Return the folder for data that the app saves by itself."""
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base) / APP_DIR


class Store:
    """Reads and writes the app's files in one folder."""

    def __init__(self, directory: Path) -> None:
        self._calendar_file = directory / "calendar.json"
        self._choices_file = directory / "choices.json"
        self._handled_file = directory / "handled.json"
        self._volume_file = directory / "volume.json"

    def save_calendar(self, calendar: SavedCalendar) -> None:
        """Replace the saved calendar."""
        data = {
            "fetched_at": calendar.fetched_at.isoformat(),
            "meetings": [_meeting_to_json(meeting) for meeting in calendar.meetings],
        }
        _write_json(self._calendar_file, data)

    def load_calendar(self) -> SavedCalendar | None:
        """Return the saved calendar, or None if nothing was saved yet."""
        data = _read_json(self._calendar_file)
        if data is None:
            return None
        try:
            return SavedCalendar(
                fetched_at=_parse_time(data["fetched_at"]),
                meetings=[_meeting_from_json(item) for item in data["meetings"]],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise StoreError(f"Invalid data in {self._calendar_file}: {exc!r}") from exc

    def save_choices(self, choices: Choices) -> None:
        """Replace the saved choices."""
        data = {
            "events": {id_: choice.value for id_, choice in choices.events.items()},
            "muted_series": sorted(choices.muted_series),
        }
        _write_json(self._choices_file, data)

    def load_choices(self) -> Choices:
        """Return the saved choices, or empty ones if nothing was saved yet."""
        data = _read_json(self._choices_file)
        if data is None:
            return Choices()
        try:
            events = data["events"].items()
            return Choices(
                events={id_: EventChoice(value) for id_, value in events},
                muted_series=set(data["muted_series"]),
            )
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise StoreError(f"Invalid data in {self._choices_file}: {exc!r}") from exc

    def set_aside_choices(self) -> None:
        """Rename a damaged file, so that the next save does not destroy it."""
        try:
            self._choices_file.replace(
                self._choices_file.with_name("choices.damaged.json")
            )
        except OSError as exc:
            raise StoreError(f"Cannot rename {self._choices_file}: {exc}") from exc

    def save_handled(self, handled: dict[str, Handled]) -> None:
        """Replace the saved reactions to alarms."""
        data = {
            id_: {
                "meeting_start": item.meeting_start.isoformat(),
                "until": item.until.isoformat(),
                "joined_early": item.joined_early,
            }
            for id_, item in handled.items()
        }
        _write_json(self._handled_file, data)

    def load_handled(self) -> dict[str, Handled]:
        """Return the saved reactions, by event ID."""
        data = _read_json(self._handled_file)
        if data is None:
            return {}
        try:
            return {
                id_: Handled(
                    meeting_start=_parse_time(item["meeting_start"]),
                    until=_parse_time(item["until"]),
                    # Missing in files from older versions.
                    joined_early=bool(item.get("joined_early")),
                )
                for id_, item in data.items()
            }
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise StoreError(f"Invalid data in {self._handled_file}: {exc!r}") from exc

    def save_volume(self, volume: SavedVolume | None) -> None:
        """Replace the saved volume. None means that there is nothing to put back."""
        _write_json(self._volume_file, asdict(volume) if volume else None)

    def load_volume(self) -> SavedVolume | None:
        """Return the volume to put back, or None if it was not changed."""
        data = _read_json(self._volume_file)
        if data is None:
            return None
        try:
            return SavedVolume(
                output_name=str(data["output_name"]),
                before_alarm=int(data["before_alarm"]),
                during_alarm=int(data["during_alarm"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise StoreError(f"Invalid data in {self._volume_file}: {exc!r}") from exc


def _meeting_to_json(meeting: Meeting) -> dict[str, Any]:
    data = asdict(meeting)
    data["start"] = meeting.start.isoformat()
    data["end"] = meeting.end.isoformat()
    return data


def _meeting_from_json(data: dict[str, Any]) -> Meeting:
    start, end = _parse_time(data["start"]), _parse_time(data["end"])
    return Meeting(**{**data, "start": start, "end": end})


def _parse_time(text: str) -> datetime:
    time = datetime.fromisoformat(text)
    # Python refuses to compare times with and without a timezone, so a single one
    # would break the scheduler for all meetings.
    if time.tzinfo is None:
        raise ValueError(f"no timezone in {text}")
    return time


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise StoreError(f"Cannot read {path}: {exc}") from exc


def _write_json(path: Path, data: Any) -> None:
    try:
        write_json(path, data)
    except (OSError, ValueError) as exc:
        raise StoreError(f"Cannot write {path}: {exc}") from exc
