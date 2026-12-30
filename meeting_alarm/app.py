# SPDX-License-Identifier: MIT
"""Connects the calendar, the scheduler, the alarm window and the sound."""

import logging
import shutil
import signal
import sys
from datetime import UTC, datetime, timedelta
from types import TracebackType

from PyQt5.QtCore import QObject, QProcess, QTimer, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import QApplication

from .calendar_poller import CalendarPoller
from .config import Config
from .meeting import Meeting
from .rules import Choices, EventChoice
from .scheduler import Alarm, Handled, due_alarms
from .sound import LoopingSound
from .store import SavedCalendar, Store, StoreError
from .ui.alarm_window import AlarmWindow
from .volume import AlarmVolume

TICK_INTERVAL_MS = 1000

logger = logging.getLogger(__name__)


class AlarmApp(QObject):
    """Rings for the coming meetings until the user reacts."""

    def __init__(self, config: Config, store: Store) -> None:
        super().__init__()
        self._config = config
        self._store = store
        self._meetings: list[Meeting] = []
        self._choices = Choices()
        self._handled: dict[str, Handled] = {}
        self._load_saved_state()

        self._sound = create_sound(config, store)
        self._window = AlarmWindow()
        self._window.got_it.connect(self._on_got_it)
        self._window.join.connect(self._on_join)
        self._window.skip.connect(self._on_skip)
        self._window.mute_series.connect(self._on_mute_series)

        self._calendar = CalendarPoller(config.calendar_client)
        self._calendar.fetched.connect(self._on_calendar_fetched)
        self._calendar.failed.connect(self._on_calendar_failed)

        self._ticker = QTimer(self)
        self._ticker.setInterval(TICK_INTERVAL_MS)
        self._ticker.timeout.connect(self.refresh)

    def start(self) -> None:
        """Start reading the calendar and watching the clock."""
        self._calendar.start()
        self._ticker.start()

    def stop(self) -> None:
        """Stop ringing, so that the user's own volume comes back."""
        self._ticker.stop()
        self._sound.stop()

    def refresh(self) -> None:
        """Show and play whatever should be ringing now."""
        now = datetime.now(UTC)
        alarms = due_alarms(
            self._meetings, self._choices, self._config.stages, self._handled, now
        )
        if alarms:
            self._sound.start()
            self._window.show_alarm(
                alarms[0], now, len(alarms) - 1, self._sound.problem
            )
        else:
            self._sound.stop()
            self._window.dismiss()

    def _load_saved_state(self) -> None:
        # Ringing too often is better than not running at all, so a damaged file only
        # costs its own data. They are loaded separately for the same reason.
        try:
            saved = self._store.load_calendar()
            self._meetings = saved.meetings if saved else []
        except StoreError as exc:
            logger.warning("%s", exc)
        try:
            self._choices = self._store.load_choices()
        except StoreError as exc:
            logger.warning("%s", exc)
        try:
            self._handled = self._store.load_handled()
        except StoreError as exc:
            logger.warning("%s", exc)

    def _on_calendar_fetched(self, meetings: list[Meeting]) -> None:
        self._meetings = meetings
        calendar = SavedCalendar(fetched_at=datetime.now(UTC), meetings=meetings)
        try:
            self._store.save_calendar(calendar)
        except StoreError as exc:
            logger.warning("%s", exc)

    def _on_calendar_failed(self, reason: str) -> None:
        logger.warning("%s", reason)

    def _on_got_it(self, alarm: Alarm) -> None:
        self._mark_handled(alarm.meeting, until=alarm.rings_at)
        self.refresh()

    def _on_join(self, alarm: Alarm) -> None:
        if alarm.meeting.join_url and open_link(alarm.meeting.join_url):
            # No stage rings after the start, so this covers all of them.
            self._mark_handled(alarm.meeting, until=alarm.meeting.start)
            self.refresh()
        else:
            logger.error("The meeting link could not be opened")

    def _on_skip(self, alarm: Alarm) -> None:
        self._choices.events[alarm.meeting.id] = EventChoice.SKIP
        self._save_choices()
        self.refresh()

    def _on_mute_series(self, alarm: Alarm) -> None:
        if alarm.meeting.series_id:
            self._choices.muted_series.add(alarm.meeting.series_id)
            # "Always ring" would win over the muted series and keep this one ringing.
            self._choices.events.pop(alarm.meeting.id, None)
            self._save_choices()
            self.refresh()

    def _save_choices(self) -> None:
        try:
            self._store.save_choices(self._choices)
        except StoreError as exc:
            logger.warning("%s", exc)

    def _mark_handled(self, meeting: Meeting, until: datetime) -> None:
        self._handled[meeting.id] = Handled(meeting.start, until)
        # Meetings that left the calendar would otherwise pile up in the file forever.
        current_ids = {meeting.id for meeting in self._meetings}
        self._handled = {
            id_: handled for id_, handled in self._handled.items() if id_ in current_ids
        }
        try:
            self._store.save_handled(self._handled)
        except StoreError as exc:
            logger.warning("%s", exc)


def create_sound(config: Config, store: Store) -> LoopingSound:
    """Prepare the sound that the user chose."""
    volume = AlarmVolume(config.sound_output, config.alarm_volume, store)
    return LoopingSound(config.alarm_sound, config.sound_output, volume)


def open_link(url: str) -> bool:
    """Open a meeting link and return whether that worked."""
    # Edge comes first because calls are detected by watching Edge.
    edge = shutil.which("microsoft-edge")
    if edge and QProcess.startDetached(edge, [url]):
        return True
    return QDesktopServices.openUrl(QUrl(url))


def create_qt_app() -> QApplication:
    """Prepare Qt for an app that mostly has no open window."""
    qt_app = QApplication(["linux-meeting-alarm"])
    qt_app.setQuitOnLastWindowClosed(False)
    # The alarm refuses to be closed, which must not block logging out.
    qt_app.setFallbackSessionManagementEnabled(False)
    # Stopped by Ctrl+C, by the system or by closing the terminal. Without this, Python
    # would end at once and leave the speakers at the alarm volume.
    for signal_number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        # `nohup` asks to ignore the closed terminal, and that has to stay so.
        if signal.getsignal(signal_number) != signal.SIG_IGN:
            signal.signal(signal_number, quit_soon)
    sys.excepthook = exit_after_error
    return qt_app


def quit_soon(*_: object) -> None:
    """Stop the app, even if Qt has not fully started yet."""
    # Qt ignores a direct call to quit until its event loop runs.
    QTimer.singleShot(0, QApplication.quit)


def exit_after_error(
    kind: type[BaseException], error: BaseException, traceback: TracebackType | None
) -> None:
    """Stop the app after an unexpected error.

    Ubuntu's crash reporter makes Qt carry on instead, which would leave the app
    running but unable to ring.
    """
    sys.__excepthook__(kind, error, traceback)
    QApplication.exit(1)


def run_app(config: Config, store: Store) -> int:
    """Run in the background until the app is stopped."""
    qt_app = create_qt_app()
    alarm_app = AlarmApp(config, store)
    alarm_app.start()
    exit_code = qt_app.exec()
    alarm_app.stop()
    return exit_code


def run_test_alarm(config: Config, store: Store, stage_index: int) -> int:
    """Ring for an invented meeting until any button is clicked."""
    qt_app = create_qt_app()
    alarm = example_alarm(config, stage_index)
    sound = create_sound(config, store)
    window = AlarmWindow()

    def refresh() -> None:
        window.show_alarm(alarm, datetime.now(UTC), 0, sound.problem)

    for reaction in (window.got_it, window.join, window.skip, window.mute_series):
        reaction.connect(qt_app.quit)
    ticker = QTimer()
    ticker.timeout.connect(refresh)
    ticker.start(TICK_INTERVAL_MS)
    sound.start()
    refresh()
    exit_code = qt_app.exec()
    sound.stop()
    return exit_code


def example_alarm(config: Config, stage_index: int) -> Alarm:
    """Return an alarm that shows every button."""
    now = datetime.now(UTC)
    start = now + timedelta(minutes=config.stages[stage_index].minutes_before)
    meeting = Meeting(
        id="test",
        title="Test alarm",
        start=start,
        end=start + timedelta(minutes=30),
        show_as="busy",
        response="accepted",
        all_day=False,
        cancelled=False,
        series_id="test",
        join_url="https://example.com",
    )
    return Alarm(meeting, stage_index, rings_at=now)
