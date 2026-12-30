# SPDX-License-Identifier: MIT
"""Reads the calendar in the background, so a slow network cannot freeze an alarm."""

import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PyQt5.QtCore import QObject, QTimer, pyqtBoundSignal, pyqtSignal

from .calendar_source import CalendarError, fetch_meetings, load_client

POLL_INTERVAL_MS = 2 * 60 * 1000


class CalendarPoller(QObject):
    """Reads the calendar every 2 minutes and reports the result as a signal."""

    fetched = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, client_path: Path) -> None:
        super().__init__()
        self._client_path = client_path
        self._client: Any = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._poll)

    def start(self) -> None:
        """Read the calendar now, and then regularly."""
        self._timer.start()
        self._poll()

    def stop(self) -> None:
        """Stop reading, and ignore an answer that is still on its way."""
        self._timer.stop()
        with self._lock:
            self._thread = None

    def _poll(self) -> None:
        if self._thread and self._thread.is_alive():
            # The sign-in has no time limit, so waiting for it could stop all updates.
            self.failed.emit("The calendar did not answer in time, trying again.")
            self._client = None
        # A daemon thread does not keep the app open when it quits during a request.
        self._thread = threading.Thread(target=self._fetch, daemon=True)
        self._thread.start()

    def _fetch(self) -> None:
        try:
            if self._client is None:
                self._client = load_client(self._client_path)
            meetings = fetch_meetings(self._client, datetime.now(UTC))
        except CalendarError as exc:
            self._report(self.failed, str(exc))
        else:
            self._report(self.fetched, meetings)

    def _report(self, signal: pyqtBoundSignal, result: object) -> None:
        # After a newer request, this result may be outdated. After a stop, Qt may
        # already be shutting down, and using it then could crash the app. The lock
        # makes sure that a stop cannot happen between the check and the signal.
        with self._lock:
            if threading.current_thread() is self._thread:
                signal.emit(result)
