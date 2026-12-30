# SPDX-License-Identifier: MIT
"""Reads meetings from Microsoft Graph, without ever changing the calendar."""

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .meeting import Meeting

DAYS_AHEAD = 7
EVENT_FIELDS = (
    "id,seriesMasterId,subject,start,end,isAllDay,isCancelled,"
    "showAs,responseStatus,onlineMeeting"
)

# Skipped meetings are remembered by ID, so the IDs must not change. Immutable IDs
# are the ones Graph promises to keep. The timezone is set here, not through
# `timezone_prefer`, because this header replaces the one GraphClient would build.
REQUEST_HEADERS = {"Prefer": 'outlook.timezone="UTC", IdType="ImmutableId"'}


class CalendarError(Exception):
    """The calendar could not be read."""


def load_client(server_path: Path) -> Any:
    """Create a GraphClient from the calendar client's `server.py`."""
    if not server_path.is_file():
        raise CalendarError(f"Calendar client not found: {server_path}")
    spec = importlib.util.spec_from_file_location("calendar_client", server_path)
    if spec is None or spec.loader is None:
        raise CalendarError(f"Calendar client is not a Python file: {server_path}")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        return module.GraphClient()
    except Exception as exc:
        raise CalendarError(f"Cannot load {server_path}: {exc!r}") from exc


def fetch_meetings(client: Any, now: datetime) -> list[Meeting]:
    """Return all events from now until 7 days ahead, ordered by start time."""
    # Broad on purpose: D-Bus, network and data errors share no base class, and
    # any of them must lead to the saved calendar instead of a crash.
    try:
        events = _fetch_events(client, now, now + timedelta(days=DAYS_AHEAD))
        meetings = [parse_event(event) for event in events]
    except Exception as exc:
        raise CalendarError(f"Cannot read the calendar: {exc!r}") from exc
    return sorted(meetings, key=lambda meeting: meeting.start)


def _fetch_events(client: Any, start: datetime, end: datetime) -> list[dict[str, Any]]:
    query: dict[str, str] | None = {
        "startDateTime": start.isoformat(),
        "endDateTime": end.isoformat(),
        "$select": EVENT_FIELDS,
        "$top": "100",
    }
    url: str | None = "/me/calendarView"
    events: list[dict[str, Any]] = []
    while url:
        page = client.request("GET", url, query=query, extra_headers=REQUEST_HEADERS)
        events.extend(page["value"])
        url = page.get("@odata.nextLink")
        # The next link already includes the query.
        query = None
    return events


def parse_event(event: dict[str, Any]) -> Meeting:
    """Convert a Graph event to a Meeting."""
    # Graph sends null, not just a missing key, for fields without a value.
    response_status = event.get("responseStatus") or {}
    online_meeting = event.get("onlineMeeting") or {}
    join_url = online_meeting.get("joinUrl") or ""
    return Meeting(
        id=event["id"],
        title=_clean_title(event.get("subject") or "(No title)"),
        start=_parse_time(event["start"]),
        end=_parse_time(event["end"]),
        show_as=event["showAs"],
        response=response_status.get("response") or "none",
        all_day=event["isAllDay"],
        cancelled=event["isCancelled"],
        series_id=event.get("seriesMasterId"),
        # Links come from other people, so anything but a web address is dropped.
        join_url=join_url if join_url.startswith("https://") else None,
    )


def _clean_title(title: str) -> str:
    # A title cut off in the middle of an emoji cannot be printed or saved.
    return title.encode("utf-8", errors="replace").decode("utf-8")


def _parse_time(value: dict[str, str]) -> datetime:
    # A silently wrong timezone would make every alarm ring at the wrong time.
    if value["timeZone"] != "UTC":
        raise ValueError(f"expected UTC, got {value['timeZone']}")
    return datetime.fromisoformat(value["dateTime"]).replace(tzinfo=UTC)
