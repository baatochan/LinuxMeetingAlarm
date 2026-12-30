# SPDX-License-Identifier: MIT
"""The full-screen alarm."""

import math
import time
from datetime import datetime

from PyQt5.QtCore import Qt, pyqtBoundSignal, pyqtSignal
from PyQt5.QtGui import QCloseEvent, QGuiApplication
from PyQt5.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..scheduler import Alarm

# One for each stage, and one for the last alarm.
STAGE_COLORS = ("#4d9dff", "#ff9f1c", "#ff4d4d", "#ff5cd6")
MAX_TITLE_LENGTH = 120
LONG_TITLE_LENGTH = 30
IGNORE_CLICKS_SECONDS = 1.0

STYLE = """
#alarm {{ background: #11141b; border: 14px solid {accent}; }}
QLabel {{ color: #f2f4f8; }}
#countdown {{ color: {accent}; font-size: 52px; font-weight: bold; }}
#title {{ font-size: {title_size}px; font-weight: bold; }}
#time {{ color: #b6bdca; font-size: 36px; }}
#others {{ color: #b6bdca; font-size: 22px; }}
#warning {{ color: #ffd166; font-size: 22px; }}
QPushButton {{ border-radius: 10px; font-size: 30px; font-weight: bold; }}
#main {{ background: {accent}; color: #11141b; }}
#main:hover {{ background: #ffffff; }}
#second {{ background: #2a303d; color: #f2f4f8; }}
#second:hover {{ background: #3b4456; }}
#link {{ color: #b6bdca; font-size: 22px; font-weight: normal; padding: 6px 20px; }}
#link:hover {{ color: #ffffff; text-decoration: underline; }}
"""


class AlarmWindow(QWidget):
    """Covers the primary screen until the user clicks one of the buttons."""

    got_it = pyqtSignal(Alarm)
    join = pyqtSignal(Alarm)
    skip = pyqtSignal(Alarm)
    mute_series = pyqtSignal(Alarm)

    def __init__(self) -> None:
        super().__init__()
        self._alarm: Alarm | None = None
        self._alarm_shown_at = 0.0
        # Bypassing the window manager keeps the alarm above full-screen apps, and
        # leaves no way to close or minimise it by accident.
        self.setWindowFlags(Qt.X11BypassWindowManagerHint | Qt.FramelessWindowHint)
        self.setObjectName("alarm")
        self.setAttribute(Qt.WA_StyledBackground)

        self._countdown = self._label("countdown")
        self._title = self._label("title")
        self._time = self._label("time")
        self._others = self._label("others")
        self._warning = self._label("warning")
        self._join_button = self._button("Join", "main", self.join)
        self._got_it_button = self._button("Got it", "second", self.got_it)
        self._skip_button = self._button("Skip this meeting", "link", self.skip)
        self._mute_button = self._button("Mute series", "link", self.mute_series)
        self._arrange()

    def show_alarm(
        self, alarm: Alarm, now: datetime, other_alarms: int, warning: str | None
    ) -> None:
        """Show the alarm, or refresh it if it is already open."""
        if alarm != self._alarm:
            self._alarm = alarm
            self._alarm_shown_at = time.monotonic()
            self._show_meeting(alarm)
            # An open menu or list would swallow the first click on the alarm. Qt only
            # closes them by itself if the alarm window was hidden before.
            while popup := QApplication.activePopupWidget():
                popup.close()
        self._countdown.setText(countdown_text(alarm.meeting.start, now))
        self._others.setText(_others_text(other_alarms))
        self._warning.setText(warning or "")
        # Repeated on every refresh, because screens can be plugged in or out and
        # other windows can be raised while the alarm is open.
        self.setGeometry(QGuiApplication.primaryScreen().geometry())
        self.show()
        self.raise_()

    def dismiss(self) -> None:
        """Hide the window."""
        self._alarm = None
        self.hide()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        """Refuse to close, because only the buttons count as a reaction."""
        event.ignore()

    def _show_meeting(self, alarm: Alarm) -> None:
        meeting = alarm.meeting
        title = meeting.title
        if len(title) > MAX_TITLE_LENGTH:
            title = title[:MAX_TITLE_LENGTH] + "…"
        start, end = meeting.start.astimezone(), meeting.end.astimezone()
        note = "  ·  You are not in a call" if alarm.is_last else ""
        self._title.setText(title)
        self._time.setText(f"{start:%H:%M} - {end:%H:%M}{note}")
        self._join_button.setVisible(meeting.join_url is not None)
        self._mute_button.setVisible(meeting.series_id is not None)
        self.setStyleSheet(
            STYLE.format(
                accent=STAGE_COLORS[alarm.stage_index],
                title_size=72 if len(title) <= LONG_TITLE_LENGTH else 40,
            )
        )

    def _label(self, name: str) -> QLabel:
        label = QLabel(self)
        label.setObjectName(name)
        label.setAlignment(Qt.AlignCenter)
        label.setWordWrap(True)
        # Titles come from other people and must not be interpreted as HTML.
        label.setTextFormat(Qt.PlainText)
        # One very long word, like a link, would make the window wider than the screen.
        label.setMinimumWidth(1)
        return label

    def _button(self, text: str, name: str, reaction: pyqtBoundSignal) -> QPushButton:
        button = QPushButton(text, self)
        button.setObjectName(name)
        # Without focus, Enter and Space cannot press the button.
        button.setFocusPolicy(Qt.NoFocus)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(lambda: self._react(reaction))
        if name == "link":
            button.setFlat(True)
        else:
            button.setFixedSize(420, 72)
        return button

    def _react(self, reaction: pyqtBoundSignal) -> None:
        # A click meant for the window below, or the second half of a double click on
        # the previous alarm, must not dismiss an alarm that nobody has read yet.
        shown_for = time.monotonic() - self._alarm_shown_at
        if self._alarm and shown_for >= IGNORE_CLICKS_SECONDS:
            reaction.emit(self._alarm)

    def _arrange(self) -> None:
        links = QHBoxLayout()
        links.addStretch()
        links.addWidget(self._skip_button)
        links.addWidget(self._mute_button)
        links.addStretch()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(120, 20, 120, 20)
        layout.setSpacing(0)
        layout.addStretch(3)
        layout.addWidget(self._countdown)
        layout.addSpacing(24)
        layout.addWidget(self._title)
        layout.addSpacing(16)
        layout.addWidget(self._time)
        layout.addStretch(2)
        layout.addWidget(self._join_button, alignment=Qt.AlignHCenter)
        layout.addSpacing(16)
        layout.addWidget(self._got_it_button, alignment=Qt.AlignHCenter)
        layout.addSpacing(16)
        layout.addLayout(links)
        layout.addStretch(2)
        layout.addWidget(self._others)
        layout.addWidget(self._warning)


def countdown_text(start: datetime, now: datetime) -> str:
    """Describe how far away the start is."""
    seconds = math.ceil((start - now).total_seconds())
    if seconds > 0:
        return f"STARTS IN {seconds // 60}:{seconds % 60:02}"
    minutes_ago = -seconds // 60
    return f"STARTED {minutes_ago} MIN AGO" if minutes_ago else "STARTING NOW"


def _others_text(count: int) -> str:
    if count == 0:
        return ""
    return f"{count} more {'meeting is' if count == 1 else 'meetings are'} waiting"
