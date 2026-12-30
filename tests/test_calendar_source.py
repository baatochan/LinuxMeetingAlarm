# SPDX-License-Identifier: MIT
import tempfile
import unittest
from datetime import UTC, datetime
from http.client import IncompleteRead
from pathlib import Path

from meeting_alarm.calendar_source import (
    CalendarError,
    fetch_meetings,
    load_client,
    parse_event,
)

from .examples import NOW


def example_event(**changes):
    event = {
        "id": "event-1",
        "seriesMasterId": None,
        "subject": "Example meeting",
        "start": {"dateTime": "2030-01-07T09:15:00.0000000", "timeZone": "UTC"},
        "end": {"dateTime": "2030-01-07T09:45:00.0000000", "timeZone": "UTC"},
        "isAllDay": False,
        "isCancelled": False,
        "showAs": "busy",
        "responseStatus": {"response": "accepted"},
        "onlineMeeting": None,
    }
    return {**event, **changes}


class FakeClient:
    """Stands in for GraphClient and returns the given pages in order."""

    def __init__(self, *pages):
        self.pages = list(pages)
        self.requests = []

    def request(self, method, path, *, query=None, extra_headers=None):
        self.requests.append((method, path, query, extra_headers))
        page = self.pages.pop(0)
        if isinstance(page, Exception):
            raise page
        return page


class ParseEventTest(unittest.TestCase):
    def test_event_with_every_field(self):
        meeting = parse_event(
            example_event(
                seriesMasterId="series-1",
                isCancelled=True,
                onlineMeeting={"joinUrl": "https://example.com/join"},
            )
        )
        self.assertEqual(meeting.id, "event-1")
        self.assertEqual(meeting.title, "Example meeting")
        self.assertEqual(meeting.start, datetime(2030, 1, 7, 9, 15, tzinfo=UTC))
        self.assertEqual(meeting.end, datetime(2030, 1, 7, 9, 45, tzinfo=UTC))
        self.assertEqual(meeting.show_as, "busy")
        self.assertEqual(meeting.response, "accepted")
        self.assertFalse(meeting.all_day)
        self.assertTrue(meeting.cancelled)
        self.assertEqual(meeting.series_id, "series-1")
        self.assertEqual(meeting.join_url, "https://example.com/join")

    def test_event_with_empty_fields(self):
        meeting = parse_event(example_event(subject=None, responseStatus=None))
        self.assertEqual(meeting.title, "(No title)")
        self.assertEqual(meeting.response, "none")
        self.assertIsNone(meeting.series_id)
        self.assertIsNone(meeting.join_url)

    def test_only_web_links_are_kept(self):
        for url in ("file:///etc/passwd", "--some-option", ""):
            meeting = parse_event(example_event(onlineMeeting={"joinUrl": url}))
            with self.subTest(url=url):
                self.assertIsNone(meeting.join_url)

    def test_title_with_half_an_emoji_can_be_printed_and_saved(self):
        meeting = parse_event(example_event(subject="Party \ud83c"))
        self.assertEqual(meeting.title, "Party ?")


class FetchMeetingsTest(unittest.TestCase):
    def test_reads_every_page_and_sorts_by_start(self):
        later = example_event(id="later")
        earlier = example_event(
            id="earlier",
            start={"dateTime": "2030-01-07T08:30:00.0000000", "timeZone": "UTC"},
        )
        next_page = "https://example.com/page-2"
        client = FakeClient(
            {"value": [later], "@odata.nextLink": next_page}, {"value": [earlier]}
        )

        meetings = fetch_meetings(client, NOW)

        self.assertEqual([meeting.id for meeting in meetings], ["earlier", "later"])
        _, first_path, _, _ = client.requests[0]
        _, second_path, second_query, _ = client.requests[1]
        self.assertEqual(first_path, "/me/calendarView")
        self.assertEqual(second_path, next_page)
        self.assertIsNone(second_query)

    def test_every_request_only_reads_and_asks_for_utc_and_immutable_ids(self):
        client = FakeClient(
            {"value": [], "@odata.nextLink": "https://example.com/page-2"},
            {"value": []},
        )
        fetch_meetings(client, NOW)
        for method, _, _, headers in client.requests:
            self.assertEqual(method, "GET")
            self.assertIn('outlook.timezone="UTC"', headers["Prefer"])
            self.assertIn('IdType="ImmutableId"', headers["Prefer"])

    def test_asks_for_seven_days(self):
        client = FakeClient({"value": []})
        fetch_meetings(client, NOW)
        _, _, query, _ = client.requests[0]
        self.assertEqual(query["startDateTime"], "2030-01-07T08:00:00+00:00")
        self.assertEqual(query["endDateTime"], "2030-01-14T08:00:00+00:00")

    def test_asks_for_every_field_that_is_used(self):
        client = FakeClient({"value": []})
        fetch_meetings(client, NOW)
        _, _, query, _ = client.requests[0]
        self.assertEqual(set(query["$select"].split(",")), set(example_event()))

    def test_every_failure_becomes_a_calendar_error(self):
        local_time = {"dateTime": "2030-01-07T09:15:00", "timeZone": "Local"}
        failures = {
            "client error": RuntimeError("offline"),
            "timeout": TimeoutError(),
            "connection lost during the response": IncompleteRead(b""),
            "unexpected response": {},
            "wrong timezone": {"value": [example_event(start=local_time)]},
        }
        for name, failure in failures.items():
            with self.subTest(name), self.assertRaises(CalendarError):
                fetch_meetings(FakeClient(failure), NOW)


class LoadClientTest(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.server = Path(temp_dir.name) / "server.py"

    def test_creates_the_client(self):
        self.server.write_text("class GraphClient:\n    name = 'example'\n")
        self.assertEqual(load_client(self.server).name, "example")

    def test_missing_file(self):
        with self.assertRaises(CalendarError):
            load_client(self.server)

    def test_broken_file(self):
        self.server.write_text("raise ValueError('broken')\n")
        with self.assertRaises(CalendarError):
            load_client(self.server)


if __name__ == "__main__":
    unittest.main()
