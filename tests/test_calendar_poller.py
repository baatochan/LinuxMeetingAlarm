# SPDX-License-Identifier: MIT
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from meeting_alarm.calendar_poller import CalendarPoller
from meeting_alarm.calendar_source import CalendarError

from .examples import example_meeting
from .qt import wait_until


class CalendarPollerTest(unittest.TestCase):
    def setUp(self):
        self.load_client = self.patch("load_client")
        self.fetch_meetings = self.patch("fetch_meetings")
        with patch("meeting_alarm.calendar_poller.POLL_INTERVAL_MS", 10):
            self.poller = CalendarPoller(Path("server.py"))
        self.fetched = []
        self.failed = []
        self.poller.fetched.connect(self.fetched.append)
        self.poller.failed.connect(self.failed.append)
        self.addCleanup(self.poller.stop)

    def patch(self, name):
        patcher = patch(f"meeting_alarm.calendar_poller.{name}")
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_reads_regularly_with_the_same_client(self):
        self.fetch_meetings.return_value = [example_meeting()]
        self.poller.start()
        self.assertTrue(wait_until(lambda: len(self.fetched) >= 2))
        self.assertEqual(self.fetched[0], [example_meeting()])
        self.load_client.assert_called_once_with(Path("server.py"))

    def test_keeps_trying_after_a_failure(self):
        self.load_client.side_effect = [CalendarError("offline"), "client"]
        self.fetch_meetings.return_value = []
        self.poller.start()
        self.assertTrue(wait_until(lambda: self.fetched))
        self.assertEqual(self.failed, ["offline"])

    def test_answer_after_a_stop_is_ignored(self):
        answer = threading.Event()
        self.fetch_meetings.side_effect = lambda *_: answer.wait(5) and []
        self.poller.start()
        thread = self.poller._thread
        self.poller.stop()
        answer.set()
        thread.join(5)
        self.assertFalse(wait_until(lambda: self.fetched, timeout=0.05))

    def test_stuck_request_is_replaced_and_its_late_answer_ignored(self):
        late_answer = threading.Event()
        self.addCleanup(late_answer.set)
        stuck_threads = []

        def fetch(*_):
            if not stuck_threads:
                stuck_threads.append(threading.current_thread())
                late_answer.wait(5)
                return ["late"]
            return ["new"]

        self.fetch_meetings.side_effect = fetch
        self.poller.start()
        self.assertTrue(wait_until(lambda: self.fetched))
        self.assertIn("did not answer", self.failed[0])
        self.assertEqual(self.load_client.call_count, 2)

        late_answer.set()
        self.assertTrue(wait_until(lambda: not stuck_threads[0].is_alive()))
        wait_until(lambda: False, timeout=0.05)
        self.assertNotIn(["late"], self.fetched)


if __name__ == "__main__":
    unittest.main()
