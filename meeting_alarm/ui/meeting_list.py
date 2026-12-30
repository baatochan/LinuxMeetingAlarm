# SPDX-License-Identifier: MIT
"""The small window with the coming meetings that opens from the tray icon."""

from collections.abc import Sequence
from datetime import date

from PyQt5.QtCore import QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt5.QtDBus import QDBus, QDBusConnection, QDBusMessage
from PyQt5.QtGui import QGuiApplication, QScreen
from PyQt5.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..display import day_name, group_by_day, time_range
from ..meeting import Meeting
from ..rules import Choices, Decision, EventChoice, Status, decide

WIDTH = 600
MAX_HEIGHT = 700
ROW_HEIGHT = 30
# Short, because nothing else can react while it waits.
PLASMA_TIMEOUT_MS = 500
TITLE_COLUMN = 1


class MeetingList(QFrame):
    """Lists the meetings by day, with a menu to change what each one does."""

    # The second value is an EventChoice, or None to go back to the default.
    event_choice_changed = pyqtSignal(Meeting, object)
    series_mute_changed = pyqtSignal(Meeting, bool)

    def __init__(self) -> None:
        super().__init__(None, Qt.Popup)
        self.setFrameShape(QFrame.StyledPanel)
        self._shown: object = None
        self._opened_at: QPoint | None = None
        self._scroll_area = QScrollArea()
        self._scroll_area.setFrameShape(QFrame.NoFrame)
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._scroll_area)

    def show_meetings(
        self,
        meetings: Sequence[Meeting],
        choices: Choices,
        notes: Sequence[str],
        today: date,
    ) -> None:
        """Replace the content of the window."""
        muted = [meeting.series_id in choices.muted_series for meeting in meetings]
        event_choices = [choices.events.get(meeting.id) for meeting in meetings]
        content = (list(meetings), muted, event_choices, list(notes), today)
        # Building it again would close a menu that the user has just opened.
        if content == self._shown:
            return
        self._shown = content

        position = self._scroll_area.verticalScrollBar().value()
        # The change can come from a menu in the old content, so that has to survive
        # until the menu is done.
        if old_content := self._scroll_area.takeWidget():
            old_content.deleteLater()
        self._scroll_area.setWidget(
            self._build_content(meetings, choices, notes, today)
        )
        self._place()
        self._scroll_area.verticalScrollBar().setValue(position)

    def open_at(self, position: QPoint) -> None:
        """Open the window next to a position on the screen."""
        self._opened_at = position
        self._scroll_area.verticalScrollBar().setValue(0)
        self._place()
        self.show()

    def _place(self) -> None:
        """Fit the window to its content and to the screen."""
        content = self._scroll_area.widget()
        if self._opened_at is None or content is None:
            return
        screen = QGuiApplication.screenAt(self._opened_at)
        area = area_without_panels(screen or QGuiApplication.primaryScreen())
        border = 2 * self.frameWidth()
        wanted = content.layout().totalHeightForWidth(WIDTH - border) + border
        self.setFixedSize(WIDTH, min(wanted, area.height(), MAX_HEIGHT))
        self.move(place_near(self._opened_at, self.size(), area))

    def _build_content(
        self,
        meetings: Sequence[Meeting],
        choices: Choices,
        notes: Sequence[str],
        today: date,
    ) -> QWidget:
        content = QWidget()
        grid = QGridLayout(content)
        grid.setContentsMargins(16, 12, 16, 12)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(TITLE_COLUMN, 1)

        for note in notes:
            self._add_line(grid, _label(f"⚠ {note}"))
        if not meetings:
            self._add_line(grid, _label("No meetings in the next 7 days"))
        for day, day_meetings in group_by_day(meetings):
            heading = _label(day_name(day, today))
            font = heading.font()
            font.setBold(True)
            heading.setFont(font)
            heading.setContentsMargins(0, 8, 0, 0)
            self._add_line(grid, heading)
            for meeting in day_meetings:
                self._add_meeting(grid, meeting, choices)
        grid.setRowStretch(grid.rowCount(), 1)
        return content

    def _add_line(self, grid: QGridLayout, label: QLabel) -> None:
        grid.addWidget(label, grid.rowCount(), 0, 1, -1)

    def _add_meeting(
        self, grid: QGridLayout, meeting: Meeting, choices: Choices
    ) -> None:
        row = grid.rowCount()
        grid.setRowMinimumHeight(row, ROW_HEIGHT)
        decision = decide(meeting, choices)
        texts = (time_range(meeting), meeting.title, _status_text(decision))
        for column, text in enumerate(texts):
            label = _label(text)
            label.setWordWrap(column == TITLE_COLUMN)
            # Disabled text is grey in every desktop theme.
            label.setEnabled(decision.status is Status.RINGS)
            grid.addWidget(label, row, column)
        # Nothing can make these ring, so there is nothing to choose.
        if not meeting.all_day and not meeting.cancelled:
            button = self._menu_button(meeting, choices)
            grid.addWidget(button, row, len(texts))

    def _menu_button(self, meeting: Meeting, choices: Choices) -> QToolButton:
        button = QToolButton()
        button.setText("⋮")
        button.setFixedSize(ROW_HEIGHT, ROW_HEIGHT)
        button.setAutoRaise(True)
        button.setPopupMode(QToolButton.InstantPopup)
        button.setStyleSheet(
            "QToolButton { font-size: 18px; font-weight: bold; }"
            "QToolButton::menu-indicator { image: none; }"
        )
        button.setMenu(self._choice_menu(button, meeting, choices))
        return button

    def _choice_menu(
        self, parent: QWidget, meeting: Meeting, choices: Choices
    ) -> QMenu:
        menu = QMenu(parent)
        current = choices.events.get(meeting.id)
        for text, choice in (
            ("Skip this one", EventChoice.SKIP),
            ("Always ring", EventChoice.ALWAYS_RING),
        ):
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(current is choice)
            action.triggered.connect(
                lambda checked, choice=choice: self.event_choice_changed.emit(
                    meeting, choice if checked else None
                )
            )
        if meeting.series_id:
            action = menu.addAction("Mute series")
            action.setCheckable(True)
            action.setChecked(meeting.series_id in choices.muted_series)
            action.triggered.connect(
                lambda checked: self.series_mute_changed.emit(meeting, checked)
            )
        return menu


def area_without_panels(screen: QScreen) -> QRect:
    """Return the part of the screen that is not covered by a panel."""
    # Plasma is asked first, because Qt ignores panels if there are several screens.
    question = QDBusMessage.createMethodCall(
        "org.kde.plasmashell",
        "/StrutManager",
        "org.kde.PlasmaShell.StrutManager",
        "availableScreenRect",
    )
    question.setArguments([screen.name()])
    answer = QDBusConnection.sessionBus().call(question, QDBus.Block, PLASMA_TIMEOUT_MS)
    if answer.type() == QDBusMessage.ReplyMessage:
        x, y, width, height = answer.arguments()[0]
        area = QRect(x, y, width, height)
        if screen.geometry().contains(area):
            return area
    return screen.availableGeometry()


def place_near(position: QPoint, window: QSize, area: QRect) -> QPoint:
    """Return the closest place to a click that is completely inside the area.

    A click on a panel is outside the area, so the window ends up right next to the
    panel.
    """
    x = min(position.x(), area.right() + 1 - window.width())
    y = min(position.y(), area.bottom() + 1 - window.height())
    return QPoint(max(x, area.left()), max(y, area.top()))


def _status_text(decision: Decision) -> str:
    # The other statuses come from the user, who does not need to be told why.
    if decision.status is Status.SILENT:
        return f"Silent ({decision.reason})"
    return str(decision.status.value)


def _label(text: str) -> QLabel:
    label = QLabel(text)
    # Titles come from other people and must not be interpreted as HTML.
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    # One very long word, like a link, would make the text wider than the window.
    label.setMinimumWidth(1)
    return label
