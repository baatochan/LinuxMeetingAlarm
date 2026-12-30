# SPDX-License-Identifier: MIT
import unittest
from datetime import timedelta
from unittest.mock import patch

from PyQt5.QtCore import QPoint, QRect, QSize, Qt
from PyQt5.QtDBus import QDBusMessage
from PyQt5.QtWidgets import QLabel, QToolButton

from meeting_alarm.rules import Choices, EventChoice
from meeting_alarm.ui.meeting_list import (
    MeetingList,
    area_without_panels,
    place_near,
)

from .examples import NOW, example_meeting
from .qt import close_windows, qt_app

TODAY = NOW.astimezone().date()


class MeetingListTest(unittest.TestCase):
    def setUp(self):
        self.list = MeetingList()
        self.addCleanup(close_windows)
        self.changes = []
        self.list.event_choice_changed.connect(
            lambda meeting, choice: self.changes.append((meeting.id, choice))
        )
        self.list.series_mute_changed.connect(
            lambda meeting, muted: self.changes.append((meeting.series_id, muted))
        )

    def show_meetings(self, *meetings, choices=None, notes=()):
        self.list.show_meetings(meetings, choices or Choices(), notes, TODAY)

    def labels(self):
        return self.list._scroll_area.widget().findChildren(QLabel)

    def texts(self):
        return [label.text() for label in self.labels()]

    def menu_actions(self):
        [button] = self.list._scroll_area.widget().findChildren(QToolButton)
        return {action.text(): action for action in button.menu().actions()}

    def test_meetings_are_grouped_by_day(self):
        first = example_meeting(title="First")
        second = example_meeting(
            title="Second",
            start=first.start + timedelta(days=1),
            end=first.end + timedelta(days=1),
            show_as="free",
        )
        self.show_meetings(first, second)
        hours = f"{first.start.astimezone():%H:%M}-{first.end.astimezone():%H:%M}"
        self.assertEqual(
            self.texts(),
            ["Today", hours, "First", "Rings"]
            + ["Tomorrow", hours, "Second", "Silent (free)"],
        )

    def test_only_meetings_that_ring_are_not_greyed_out(self):
        cases = [
            (Choices(), "Rings", True),
            (Choices(events={"event-1": EventChoice.SKIP}), "Skipped", False),
            (Choices(muted_series={"series-1"}), "Muted", False),
        ]
        for choices, status, enabled in cases:
            self.show_meetings(example_meeting(series_id="series-1"), choices=choices)
            with self.subTest(status=status):
                _, *meeting_labels = self.labels()
                self.assertEqual(meeting_labels[-1].text(), status)
                self.assertEqual({w.isEnabled() for w in meeting_labels}, {enabled})

    def test_menu_changes_the_choices(self):
        self.show_meetings(example_meeting(series_id="series-1"))
        for action in self.menu_actions().values():
            self.assertFalse(action.isChecked())
            action.trigger()
        self.assertEqual(
            self.changes,
            [
                ("event-1", EventChoice.SKIP),
                ("event-1", EventChoice.ALWAYS_RING),
                ("series-1", True),
            ],
        )

    def test_menu_undoes_the_choices(self):
        for choice, text in (
            (EventChoice.SKIP, "Skip this one"),
            (EventChoice.ALWAYS_RING, "Always ring"),
        ):
            self.changes.clear()
            choices = Choices(events={"event-1": choice}, muted_series={"series-1"})
            self.show_meetings(example_meeting(series_id="series-1"), choices=choices)
            actions = self.menu_actions()
            checked = [name for name, action in actions.items() if action.isChecked()]
            with self.subTest(text=text):
                self.assertEqual(checked, [text, "Mute series"])
                actions[text].trigger()
                actions["Mute series"].trigger()
                self.assertEqual(self.changes, [("event-1", None), ("series-1", False)])

    def test_single_meeting_has_no_series_to_mute(self):
        self.show_meetings(example_meeting())
        self.assertEqual(list(self.menu_actions()), ["Skip this one", "Always ring"])

    def test_no_menu_if_nothing_can_be_chosen(self):
        self.show_meetings(
            example_meeting(all_day=True), example_meeting(cancelled=True)
        )
        content = self.list._scroll_area.widget()
        self.assertEqual(content.findChildren(QToolButton), [])

    def test_problems_and_empty_list(self):
        self.show_meetings(notes=["The calendar is old."])
        self.assertEqual(
            self.texts(), ["⚠ The calendar is old.", "No meetings in the next 7 days"]
        )

    def test_titles_are_never_interpreted_as_html(self):
        self.show_meetings(example_meeting(title="<b>Title</b>"))
        self.assertEqual({w.textFormat() for w in self.labels()}, {Qt.PlainText})

    def test_only_changes_replace_the_content(self):
        choices = Choices()
        self.show_meetings(example_meeting(), choices=choices)
        content = self.list._scroll_area.widget()
        self.show_meetings(example_meeting(), choices=choices)
        self.assertIs(self.list._scroll_area.widget(), content)
        choices.events["event-1"] = EventChoice.SKIP
        self.show_meetings(example_meeting(), choices=choices)
        self.assertIsNot(self.list._scroll_area.widget(), content)

    def test_menu_survives_the_change_that_it_causes(self):
        choices = Choices()

        def skip(meeting, choice):
            choices.events[meeting.id] = choice
            self.show_meetings(meeting, choices=choices)

        self.list.event_choice_changed.connect(skip)
        self.show_meetings(example_meeting(), choices=choices)
        action = self.menu_actions()["Skip this one"]
        action.trigger()
        self.assertTrue(action.isChecked())
        self.assertIn("Skipped", self.texts())

    def test_short_list_needs_no_scrolling(self):
        self.show_meetings(example_meeting(title="word " * 40), notes=["Old."])
        self.list.open_at(QPoint(0, 0))
        self.assertEqual(self.list._scroll_area.verticalScrollBar().maximum(), 0)

    def test_open_list_stays_on_the_screen_when_it_grows(self):
        area = qt_app.primaryScreen().availableGeometry()
        self.show_meetings(example_meeting())
        self.list.open_at(area.bottomRight())
        short = self.list.height()
        self.show_meetings(*[example_meeting(id=str(n)) for n in range(8)])
        self.assertGreater(self.list.height(), short)
        self.assertEqual(self.list.y() + self.list.height(), area.bottom() + 1)

    def test_list_stays_scrolled_when_a_choice_changes(self):
        meetings = [example_meeting(id=str(n)) for n in range(50)]
        self.show_meetings(*meetings)
        self.list.open_at(QPoint(0, 0))
        self.list._scroll_area.verticalScrollBar().setValue(300)
        choices = Choices(events={"20": EventChoice.SKIP})
        self.show_meetings(*meetings, choices=choices)
        self.assertEqual(self.list._scroll_area.verticalScrollBar().value(), 300)

    def test_long_list_is_not_higher_than_the_screen(self):
        meetings = [example_meeting(id=str(n), title="x" * 300) for n in range(50)]
        self.show_meetings(*meetings)
        area = qt_app.primaryScreen().availableGeometry()
        self.list.open_at(area.bottomRight())
        self.assertTrue(self.list.isVisible())
        self.assertLessEqual(self.list.height(), area.height())


class PlaceNearTest(unittest.TestCase):
    def test_window_is_next_to_the_panel_wherever_the_panel_is_clicked(self):
        area = QRect(100, 100, 1000, 800)
        size = QSize(300, 200)
        expected = {
            "top of a panel at the bottom": ((500, 900), (500, 700)),
            "bottom of a panel at the bottom": ((500, 940), (500, 700)),
            "right end of a panel at the bottom": ((1090, 920), (800, 700)),
            "panel at the top": ((500, 60), (500, 100)),
            "panel on the left": ((60, 300), (100, 300)),
            "panel on the right": ((1140, 300), (800, 300)),
        }
        for name, (click, place) in expected.items():
            with self.subTest(name):
                self.assertEqual(place_near(QPoint(*click), size, area), QPoint(*place))


class AreaWithoutPanelsTest(unittest.TestCase):
    def ask(self, answer):
        """Return the area for a given answer from Plasma."""
        with patch("meeting_alarm.ui.meeting_list.QDBusConnection") as connection:
            connection.sessionBus.return_value.call.return_value = answer
            return area_without_panels(self.screen)

    def setUp(self):
        self.screen = qt_app.primaryScreen()
        self.question = QDBusMessage.createMethodCall("a.b", "/", "a.b", "c")

    def test_uses_the_area_from_plasma(self):
        area = self.screen.geometry().adjusted(0, 0, 0, -44)
        self.assertEqual(self.ask(self.question.createReply([area.getRect()])), area)

    def test_uses_the_area_from_qt_without_a_useful_answer(self):
        answers = {
            "no Plasma": self.question.createErrorReply("a.b.Error", "No Plasma"),
            "unknown screen": self.question.createReply([(0, 0, 0, 0)]),
            "other screen": self.question.createReply([(5000, 0, 100, 100)]),
        }
        for name, answer in answers.items():
            with self.subTest(name):
                self.assertEqual(self.ask(answer), self.screen.availableGeometry())


if __name__ == "__main__":
    unittest.main()
