# SPDX-License-Identifier: MIT
"""Connects the calendar, the scheduler, the alarm window and the sound."""

import logging
import signal
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from types import TracebackType

from PyQt5.QtCore import QObject, QTimer
from PyQt5.QtGui import QCursor
from PyQt5.QtWidgets import QApplication

from .browsers import BROWSERS
from .calendar_poller import CalendarPoller
from .calls import CallDetector
from .config import Config, ConfigError, save_config
from .links import open_link
from .meeting import Meeting
from .outputs import check_output
from .phone import PhoneRinger
from .rules import Choices, EventChoice
from .scheduler import LAST_ALARM_INDEX, Alarm, Handled, due_alarms
from .sound import LoopingSound
from .store import SavedCalendar, Store, StoreError
from .summary import (
    ALARMS_OFF_TEXT,
    TrayState,
    calendar_problem,
    next_ringing_meeting,
    tray_state,
    tray_text,
)
from .ui.alarm_window import AlarmWindow
from .ui.meeting_list import MeetingList
from .ui.settings_window import SettingsWindow
from .ui.tray import Tray, load_icon
from .volume import AlarmVolume

TICK_INTERVAL_MS = 1000
OUTPUT_CHECK_INTERVAL_MS = 60 * 1000
# Looking for a call starts this long before it matters, to see whether the user is
# still in the previous meeting.
CALL_CHECK_LEAD = timedelta(seconds=5)
# Teams needs a moment to open. An alarm at the start must not cover it in that time.
JOINING_TIME = timedelta(minutes=1)

logger = logging.getLogger(__name__)


class AlarmApp(QObject):
    """Rings for the coming meetings until the user reacts."""

    def __init__(self, config: Config, store: Store) -> None:
        super().__init__()
        self._config = config
        self._store = store
        # What the user should know about, by the part of the app that has a problem.
        self._problems: dict[str, str] = {}
        saved = self._try("saved calendar", store.load_calendar)
        self._meetings = saved.meetings if saved else []
        self._calendar_read_at = saved.fetched_at if saved else None
        self._calendar_error: str | None = None
        choices = self._try("choices", store.load_choices)
        if choices is None:
            self._try("damaged choices", store.set_aside_choices)
        self._choices = choices or Choices()
        handled = self._try("reactions", store.load_handled)
        self._handled = handled or {}
        if handled is None:
            # Replaced at once, because it is not worth a warning that stays until the
            # user reacts to the next alarm.
            self._save_handled()
        self._test_alarm: Alarm | None = None
        self._calls = CallDetector(BROWSERS[config.teams_browser])

        self._sound = create_sound(config, store)
        self._phone = PhoneRinger(_phone_for_alarms(config))
        self._create_windows()

        self._calendar = CalendarPoller(config.calendar_client)
        self._calendar.fetched.connect(self._on_calendar_fetched)
        self._calendar.failed.connect(self._on_calendar_failed)

        self._ticker = QTimer(self)
        self._ticker.setInterval(TICK_INTERVAL_MS)
        self._ticker.timeout.connect(self.refresh)
        self._output_checker = QTimer(self)
        self._output_checker.setInterval(OUTPUT_CHECK_INTERVAL_MS)
        self._output_checker.timeout.connect(self._check_output)

    def start(self) -> None:
        """Start reading the calendar and watching the clock."""
        self._check_output()
        self._calendar.start()
        self._ticker.start()
        self._output_checker.start()
        self.refresh()

    def stop(self) -> None:
        """Stop ringing, so that the user's own volume comes back."""
        self._ticker.stop()
        self._output_checker.stop()
        self._calendar.stop()
        # Hiding the settings applies a number that was still being typed, which can
        # start the alarm again. So everything that rings is stopped after that.
        self._settings.hide()
        self._list.hide()
        self._window.hide()
        self._sound.stop()
        self._tray.hide()

    def refresh(self) -> None:
        """Bring the alarm, the sound and the tray icon up to date."""
        now = datetime.now(UTC)
        alarms = self._due_alarms(now, in_call=self._silence_for_call(now))
        # Not for a test alarm, because the phone has its own test in the settings.
        self._phone.follow(alarms[0] if alarms else None)
        if alarms:
            self._test_alarm = None
        elif self._test_alarm:
            alarms = [self._test_alarm]
        if alarms:
            self._settings.stop_sound_test()
            self._sound.start()
            problems = [self._sound.problem, self._phone.problem]
            warning = " ".join(problem for problem in problems if problem)
            self._window.show_alarm(alarms[0], now, len(alarms) - 1, warning)
        else:
            self._window.dismiss()
            if self._settings.is_testing_sound:
                self._sound.start()
                self._settings.show_sound_problem(self._sound.problem)
            else:
                self._sound.stop()
        self._show_state(now)

    def _due_alarms(self, now: datetime, in_call: bool) -> list[Alarm]:
        return due_alarms(
            self._meetings,
            self._choices,
            self._config.stages,
            self._config.last_alarm,
            self._handled,
            now,
            in_call,
        )

    def _silence_for_call(self, now: datetime) -> bool:
        """Silence the meetings that need no more alarms because of a call.

        Returns whether the user is in a call. That is only looked up around the alarms
        for which it matters.
        """
        soon = now + CALL_CHECK_LEAD
        # The alarms of this moment are included, because a meeting that is about to
        # end has none left soon.
        alarms = self._due_alarms(soon, in_call=False)
        alarms += self._due_alarms(now, in_call=False)
        alarms = [alarm for alarm in alarms if alarm.meeting.start <= soon]
        call = self._calls.check(now) if alarms else None
        if call is None:
            return False
        ringing_despite_call = [
            alarm.meeting.id for alarm in self._due_alarms(now, in_call=True)
        ]
        for alarm in alarms:
            meeting = alarm.meeting
            # An older call is probably the previous meeting taking longer.
            joined_since_start = call.joined_at and call.joined_at >= meeting.start
            # The last alarm is silent during a call, and so is the alarm at the start
            # after an early "Join". They have just one chance, or they would ring as
            # soon as the user leaves a call to join the next one.
            cancelled_by_call = (
                alarm.rings_at <= now and meeting.id not in ringing_despite_call
            )
            if joined_since_start or cancelled_by_call:
                # Not for longer, because the user may only have opened the page for
                # joining. The last alarm checks again whether there is a call.
                self._mark_handled(meeting, until=now)
        return True

    def _create_windows(self) -> None:
        self._window = AlarmWindow()
        for clicked, react in (
            (self._window.got_it, self._on_got_it),
            (self._window.join, self._on_join),
            (self._window.skip, self._on_skip),
            (self._window.mute_series, self._on_mute_series),
        ):
            clicked.connect(partial(self._on_reaction, react))

        self._list = MeetingList()
        self._list.event_choice_changed.connect(self._on_event_choice_changed)
        self._list.series_mute_changed.connect(self._on_series_mute_changed)

        self._settings = SettingsWindow(self._config)
        self._settings.setWindowIcon(load_icon(TrayState.NORMAL))
        self._settings.config_changed.connect(self._on_config_changed)
        self._settings.sound_test_toggled.connect(self.refresh)
        self._settings.phone_test_requested.connect(self._test_phone)
        self._phone.finished.connect(self._settings.show_phone_result)

        self._tray = Tray()
        self._tray.meetings_requested.connect(self._open_list)
        self._tray.settings_requested.connect(self._open_settings)
        self._tray.test_alarm_requested.connect(self._start_test_alarm)
        self._tray.quit_requested.connect(quit_soon)

    def _show_state(self, now: datetime) -> None:
        problems = list(self._problems.values())
        old_calendar = calendar_problem(
            self._calendar_read_at, self._calendar_error, now
        )
        if old_calendar:
            problems.insert(0, old_calendar)
        next_meeting = next_ringing_meeting(self._meetings, self._choices, now)
        state = tray_state(next_meeting, self._config.any_alarm_enabled, problems, now)
        self._tray.update(state, tray_text(state, next_meeting, problems, now))
        notes = [ALARMS_OFF_TEXT] if state is TrayState.ALARMS_OFF else []
        self._list.show_meetings(
            [meeting for meeting in self._meetings if meeting.end > now],
            self._choices,
            [*notes, *problems],
            now.astimezone().date(),
        )

    def _open_list(self) -> None:
        self._list.open_at(QCursor.pos())

    def _open_settings(self) -> None:
        self._settings.show()
        self._settings.raise_()
        self._settings.activateWindow()

    def _start_test_alarm(self) -> None:
        self._test_alarm = example_alarm(self._config, stage_index=0)
        self.refresh()

    def _test_phone(self) -> None:
        if self._config.phone.device_id:
            self._phone.ring(self._config.phone.device_id, "Test from Meeting Alarm")

    def _on_calendar_fetched(self, meetings: list[Meeting]) -> None:
        self._meetings = meetings
        self._calendar_read_at = datetime.now(UTC)
        self._calendar_error = None
        calendar = SavedCalendar(self._calendar_read_at, meetings)
        self._try("saved calendar", lambda: self._store.save_calendar(calendar))
        self.refresh()

    def _on_calendar_failed(self, reason: str) -> None:
        logger.warning("%s", reason)
        self._calendar_error = reason

    def _on_config_changed(self, config: Config) -> None:
        if config.teams_browser != self._config.teams_browser:
            self._calls = CallDetector(BROWSERS[config.teams_browser])
        self._config = config
        self._try("settings", lambda: save_config(config))
        # Stopped first, because only the old sound knows which volume to put back.
        self._sound.stop()
        self._sound = create_sound(config, self._store)
        self._phone.device_id = _phone_for_alarms(config)
        self._check_output()
        self.refresh()

    def _on_event_choice_changed(
        self, meeting: Meeting, choice: EventChoice | None
    ) -> None:
        if choice:
            self._choices.events[meeting.id] = choice
        else:
            self._choices.events.pop(meeting.id, None)
        self._save_choices()
        self.refresh()

    def _on_series_mute_changed(self, meeting: Meeting, muted: bool) -> None:
        if meeting.series_id and muted:
            self._choices.muted_series.add(meeting.series_id)
        elif meeting.series_id:
            self._choices.muted_series.discard(meeting.series_id)
        self._save_choices()
        self.refresh()

    def _on_reaction(self, react: Callable[[Alarm], None], alarm: Alarm) -> None:
        if alarm is self._test_alarm:
            self._test_alarm = None
        else:
            react(alarm)
        self.refresh()

    def _on_got_it(self, alarm: Alarm) -> None:
        self._mark_handled(alarm.meeting, until=alarm.rings_at)

    def _on_join(self, alarm: Alarm) -> None:
        browser = BROWSERS[self._config.teams_browser]
        if alarm.meeting.join_url and open_link(alarm.meeting.join_url, browser):
            # This does not stop the last alarm, because opening the link does not mean
            # that the user has really joined.
            start = alarm.meeting.start
            if start - datetime.now(UTC) > JOINING_TIME:
                just_before_start = start - timedelta(seconds=1)
                self._mark_handled(alarm.meeting, just_before_start, joined_early=True)
            else:
                self._mark_handled(alarm.meeting, until=max(alarm.rings_at, start))
        else:
            logger.error("The meeting link could not be opened")

    def _on_skip(self, alarm: Alarm) -> None:
        self._choices.events[alarm.meeting.id] = EventChoice.SKIP
        self._save_choices()

    def _on_mute_series(self, alarm: Alarm) -> None:
        if alarm.meeting.series_id:
            self._choices.muted_series.add(alarm.meeting.series_id)
            # "Always ring" would win over the muted series and keep this one ringing.
            self._choices.events.pop(alarm.meeting.id, None)
            self._save_choices()

    def _save_choices(self) -> None:
        self._try("choices", lambda: self._store.save_choices(self._choices))

    def _mark_handled(
        self, meeting: Meeting, until: datetime, joined_early: bool = False
    ) -> None:
        self._handled[meeting.id] = Handled(meeting.start, until, joined_early)
        # Meetings that left the calendar would otherwise pile up in the file forever.
        current_ids = {meeting.id for meeting in self._meetings}
        self._handled = {
            id_: handled for id_, handled in self._handled.items() if id_ in current_ids
        }
        self._save_handled()

    def _save_handled(self) -> None:
        self._try("reactions", lambda: self._store.save_handled(self._handled))

    def _check_output(self) -> None:
        problem = check_output(self._config.sound_output)
        if problem:
            self._problems["sound"] = problem
        else:
            self._problems.pop("sound", None)

    def _try[Result](self, part: str, action: Callable[[], Result]) -> Result | None:
        """Read or write a file, and tell the user if that fails.

        The app goes on without the file, because ringing too often is better than not
        ringing at all.
        """
        try:
            result = action()
        except (ConfigError, StoreError) as exc:
            logger.warning("%s", exc)
            self._problems[part] = str(exc)
            return None
        self._problems.pop(part, None)
        return result


def _phone_for_alarms(config: Config) -> str | None:
    return config.phone.device_id if config.phone.enabled else None


def create_sound(config: Config, store: Store) -> LoopingSound:
    """Prepare the sound that the user chose."""
    volume = AlarmVolume(config.sound_output, config.alarm_volume, store)
    return LoopingSound(config.alarm_sound, config.sound_output, volume)


def create_qt_app() -> QApplication:
    """Prepare Qt for an app that mostly has no open window."""
    qt_app = QApplication(["linux-meeting-alarm"])
    qt_app.setQuitOnLastWindowClosed(False)
    # The alarm refuses to be closed, which must not block logging out.
    qt_app.setFallbackSessionManagementEnabled(False)
    # Stopped by Ctrl+C, by the system or by closing the terminal. Without this, Python
    # would end at once and leave the output at the alarm volume.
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
        window.show_alarm(alarm, datetime.now(UTC), 0, sound.problem or "")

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
    if stage_index == LAST_ALARM_INDEX:
        start = now - timedelta(minutes=config.last_alarm.minutes_after)
    else:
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
