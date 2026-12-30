# SPDX-License-Identifier: MIT
"""Command line entry point: python3 -m meeting_alarm <command>"""

import argparse
import logging
import sys
from datetime import UTC, date, datetime
from itertools import groupby

from .app import run_app, run_test_alarm
from .calendar_source import CalendarError, fetch_meetings, load_client
from .config import DEFAULT_STAGES, ConfigError, load_config
from .meeting import Meeting
from .rules import Choices, decide
from .store import SavedCalendar, Store, StoreError, state_dir


def main() -> int:
    """Run the command given by the user and return the exit code."""
    parser = argparse.ArgumentParser(prog="meeting_alarm")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", help="ring for the coming meetings")
    commands.add_parser("list", help="show the next 7 days and what will ring")
    test_alarm = commands.add_parser("test-alarm", help="show how an alarm looks")
    test_alarm.add_argument(
        "--stage",
        type=int,
        choices=range(1, len(DEFAULT_STAGES) + 1),
        default=1,
        help="which of the alarm stages to show (default: 1)",
    )
    args = parser.parse_args()
    logging.basicConfig(format="%(levelname)s: %(message)s")

    store = Store(state_dir())
    try:
        if args.command == "run":
            return run_app(load_config(), store)
        if args.command == "test-alarm":
            return run_test_alarm(load_config(), store, stage_index=args.stage - 1)
        list_meetings(store, datetime.now(UTC))
    except (ConfigError, StoreError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def list_meetings(store: Store, now: datetime) -> None:
    """Print the coming meetings, from the saved copy if the calendar fails."""
    choices = store.load_choices()
    try:
        client = load_client(load_config().calendar_client)
        meetings = fetch_meetings(client, now)
    except (CalendarError, ConfigError) as exc:
        _print_warning(exc)
        meetings = _load_saved_meetings(store, now)
    else:
        _save_meetings(store, meetings, now)
    print(format_meetings(meetings, choices))


def _load_saved_meetings(store: Store, now: datetime) -> list[Meeting]:
    saved = store.load_calendar()
    if saved is None:
        raise StoreError("There is no saved copy to show instead.")
    saved_at = saved.fetched_at.astimezone()
    _print_warning(f"Showing the copy from {saved_at:%Y-%m-%d %H:%M}.")
    return [meeting for meeting in saved.meetings if meeting.end > now]


def _save_meetings(store: Store, meetings: list[Meeting], now: datetime) -> None:
    try:
        store.save_calendar(SavedCalendar(fetched_at=now, meetings=meetings))
    except StoreError as exc:
        # The fetched meetings are still correct, so they are worth showing.
        _print_warning(exc)


def _print_warning(message: object) -> None:
    print(f"Warning: {message}", file=sys.stderr)


def format_meetings(meetings: list[Meeting], choices: Choices) -> str:
    """Return the meetings as text, grouped by day."""
    if not meetings:
        return "No meetings."
    days = []
    for day, day_meetings in groupby(sorted(meetings, key=_local_day), key=_local_day):
        lines = [_format_meeting(meeting, choices) for meeting in day_meetings]
        days.append("\n".join([f"{day:%A %d %B}", *lines]))
    return "\n\n".join(days)


def _local_day(meeting: Meeting) -> date:
    # All-day events are dates stored as midnight UTC. Converting them to local time
    # would move them to the previous day west of UTC.
    if meeting.all_day:
        return meeting.start.date()
    return meeting.start.astimezone().date()


def _format_meeting(meeting: Meeting, choices: Choices) -> str:
    if meeting.all_day:
        time = "all day"
    else:
        time = f"{meeting.start.astimezone():%H:%M}-{meeting.end.astimezone():%H:%M}"
    decision = decide(meeting, choices)
    details = [decision.reason]
    if meeting.series_id:
        details.append("recurring")
    if meeting.join_url:
        details.append("has link")
    status = decision.status.value
    return f"  {time:<11}  {status:<7}  {meeting.title}  ({', '.join(details)})"


if __name__ == "__main__":
    sys.exit(main())
