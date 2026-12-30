# SPDX-License-Identifier: MIT
"""Saves the calendar copy and the user's choices between runs."""

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import APP_DIR
from .meeting import Meeting
from .rules import Choices, EventChoice


class StoreError(Exception):
    """A saved file could not be read or written."""


@dataclass(frozen=True)
class SavedCalendar:
    """The meetings from the last successful fetch."""

    fetched_at: datetime
    meetings: list[Meeting]


def state_dir() -> Path:
    """Return the folder for data that the app saves by itself."""
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base) / APP_DIR


class Store:
    """Reads and writes the app's files in one folder."""

    def __init__(self, directory: Path) -> None:
        self._calendar_file = directory / "calendar.json"
        self._choices_file = directory / "choices.json"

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
                fetched_at=datetime.fromisoformat(data["fetched_at"]),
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


def _meeting_to_json(meeting: Meeting) -> dict[str, Any]:
    data = asdict(meeting)
    data["start"] = meeting.start.isoformat()
    data["end"] = meeting.end.isoformat()
    return data


def _meeting_from_json(data: dict[str, Any]) -> Meeting:
    start = datetime.fromisoformat(data["start"])
    end = datetime.fromisoformat(data["end"])
    return Meeting(**{**data, "start": start, "end": end})


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise StoreError(f"Cannot read {path}: {exc}") from exc


def _write_json(path: Path, data: Any) -> None:
    # Writing to a temporary file first means a crash can never leave a half-written
    # file. mkstemp also makes it private, which matters for real meeting titles.
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(dir=path.parent)
        temp_file = Path(temp_name)
        try:
            with open(descriptor, "w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=2)
            temp_file.replace(path)
        finally:
            temp_file.unlink(missing_ok=True)
    except OSError as exc:
        raise StoreError(f"Cannot write {path}: {exc}") from exc
