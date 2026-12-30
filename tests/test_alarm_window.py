# SPDX-License-Identifier: MIT
import unittest
from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QMenu, QPushButton

from meeting_alarm.scheduler import LAST_ALARM_INDEX, Alarm
from meeting_alarm.ui.alarm_window import (
    LONG_TITLE_LENGTH,
    STAGE_COLORS,
    AlarmWindow,
    countdown_text,
)

from .examples import NOW, example_meeting
from .qt import close_windows

ALARM = Alarm(
    example_meeting(series_id="series-1", join_url="https://example.com/join"),
    stage_index=0,
    rings_at=NOW,
)


class CountdownTest(unittest.TestCase):
    def test_text(self):
        expected = {
            600: "STARTS IN 10:00",
            119.5: "STARTS IN 2:00",
            65: "STARTS IN 1:05",
            0.5: "STARTS IN 0:01",
            0: "STARTING NOW",
            -59: "STARTING NOW",
            -60: "STARTED 1 MIN AGO",
            -600: "STARTED 10 MIN AGO",
        }
        for seconds, text in expected.items():
            with self.subTest(seconds=seconds):
                start = NOW + timedelta(seconds=seconds)
                self.assertEqual(countdown_text(start, NOW), text)


class AlarmWindowTest(unittest.TestCase):
    def setUp(self):
        self.window = AlarmWindow()
        self.addCleanup(close_windows)
        self.reactions = []
        for name in ("got_it", "join", "skip", "mute_series"):
            signal = getattr(self.window, name)
            signal.connect(
                lambda alarm, name=name: self.reactions.append((name, alarm))
            )

    def show_alarm(self, alarm=ALARM, others=0, warning=None):
        self.window.show_alarm(alarm, NOW, others, warning)

    def visible_texts(self, kind):
        widgets = self.window.findChildren(kind)
        return [w.text() for w in widgets if w.isVisible() and w.text()]

    def click(self, text):
        [button] = [
            b for b in self.window.findChildren(QPushButton) if b.text() == text
        ]
        QTest.mouseClick(button, Qt.LeftButton)

    def ignore_clicks_for(self, seconds):
        patcher = patch("meeting_alarm.ui.alarm_window.IGNORE_CLICKS_SECONDS", seconds)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_shows_the_meeting(self):
        self.show_alarm(others=2, warning="Speakers are muted.")
        start, end = ALARM.meeting.start.astimezone(), ALARM.meeting.end.astimezone()
        self.assertEqual(
            self.visible_texts(QLabel),
            [
                "STARTS IN 60:00",
                "Example meeting",
                f"{start:%H:%M} - {end:%H:%M}",
                "2 more meetings are waiting",
                "Speakers are muted.",
            ],
        )

    def test_last_alarm_says_why_it_rings(self):
        self.show_alarm()
        self.assertNotIn("not in a call", self.window._time.text())
        self.show_alarm(replace(ALARM, stage_index=LAST_ALARM_INDEX))
        self.assertIn("not in a call", self.window._time.text())

    def test_every_title_fits_on_a_small_screen(self):
        width, height = 1280, 720
        longest_large_title = ("Wide " * 50)[:LONG_TITLE_LENGTH]
        for title in ("Short", longest_large_title, "word " * 200, "x" * 1000):
            meeting = replace(ALARM.meeting, title=title)
            self.show_alarm(replace(ALARM, meeting=meeting), others=1, warning="Muted.")
            with self.subTest(title=title[:10]):
                self.assertLessEqual(self.window.minimumSizeHint().width(), width)
                self.assertLessEqual(self.window.heightForWidth(width), height)

    def test_color_shows_the_stage(self):
        for index, color in enumerate(STAGE_COLORS):
            self.show_alarm(replace(ALARM, stage_index=index))
            with self.subTest(stage_index=index):
                self.assertIn(color, self.window.styleSheet())

    def test_titles_are_never_interpreted_as_html(self):
        for label in self.window.findChildren(QLabel):
            self.assertEqual(label.textFormat(), Qt.PlainText)

    def test_each_button_reports_its_reaction(self):
        self.ignore_clicks_for(0)
        self.show_alarm()
        for text in ("Got it", "Join", "Skip this meeting", "Mute series"):
            self.click(text)
        names = ("got_it", "join", "skip", "mute_series")
        self.assertEqual(self.reactions, [(name, ALARM) for name in names])

    def test_buttons_that_do_not_apply_are_hidden(self):
        self.show_alarm(replace(ALARM, meeting=example_meeting()))
        self.assertEqual(
            self.visible_texts(QPushButton), ["Got it", "Skip this meeting"]
        )

    def test_keyboard_and_closing_do_nothing(self):
        self.ignore_clicks_for(0)
        self.show_alarm()
        for key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space, Qt.Key_Escape):
            QTest.keyClick(self.window, key)
        for button in self.window.findChildren(QPushButton):
            self.assertEqual(button.focusPolicy(), Qt.NoFocus)
        self.window.close()
        self.assertTrue(self.window.isVisible())
        self.assertEqual(self.reactions, [])

    def test_clicks_are_ignored_until_the_alarm_could_be_read(self):
        self.ignore_clicks_for(60)
        self.show_alarm()
        self.click("Got it")
        self.assertEqual(self.reactions, [])

    def test_only_a_new_alarm_ignores_clicks_again(self):
        with patch("meeting_alarm.ui.alarm_window.time.monotonic") as clock:
            clock.return_value = 100
            self.show_alarm()
            clock.return_value = 102
            self.show_alarm()
            self.click("Got it")
            self.assertEqual(len(self.reactions), 1)

            self.show_alarm(replace(ALARM, stage_index=1))
            self.click("Got it")
            self.assertEqual(len(self.reactions), 1)

    def test_new_alarm_closes_open_menus(self):
        self.show_alarm()
        menu = QMenu()
        menu.addAction("Example")
        menu.popup(QPoint(0, 0))
        self.show_alarm()
        self.assertIs(QApplication.activePopupWidget(), menu)
        self.show_alarm(replace(ALARM, stage_index=1))
        self.assertFalse(menu.isVisible())

    def test_dismiss_hides_the_window(self):
        self.show_alarm()
        self.window.dismiss()
        self.assertFalse(self.window.isVisible())


if __name__ == "__main__":
    unittest.main()
