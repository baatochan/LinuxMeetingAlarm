# SPDX-License-Identifier: MIT
import unittest

from PyQt5.QtCore import QSize
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import QSystemTrayIcon

from meeting_alarm.summary import TrayState
from meeting_alarm.ui.tray import ICON_SIZES, ICONS, Tray, load_icon

from .qt import qt_app  # noqa: F401  (icons need the Qt application)


class IconTest(unittest.TestCase):
    def test_every_state_has_its_own_colored_icon_in_all_sizes(self):
        for state in TrayState:
            with self.subTest(state=state):
                icon = load_icon(state)
                self.assertEqual(
                    icon.availableSizes(), [QSize(size, size) for size in ICON_SIZES]
                )
                image = icon.pixmap(64, 64).toImage()
                pixels = {
                    image.pixelColor(x, y).name()
                    for x in range(64)
                    for y in range(64)
                    if image.pixelColor(x, y).alpha() == 255
                }
                self.assertIn(QColor(ICONS[state][1]).name(), pixels)


class TrayTest(unittest.TestCase):
    def setUp(self):
        self.tray = Tray()
        self.addCleanup(self.tray.hide)
        self.requests = []
        for name in ("meetings", "settings", "test_alarm", "quit"):
            signal = getattr(self.tray, f"{name}_requested")
            signal.connect(lambda name=name: self.requests.append(name))

    def test_shows_the_text(self):
        self.tray.update(TrayState.NORMAL, "First")
        self.tray.update(TrayState.NORMAL, "Second")
        self.assertEqual(self.tray._icon.toolTip(), "Second")
        self.assertTrue(self.tray._icon.isVisible())

    def test_icon_changes_with_the_state_only(self):
        self.tray.update(TrayState.NORMAL, "")
        normal = self.tray._icon.icon().cacheKey()
        self.tray.update(TrayState.NORMAL, "")
        self.assertEqual(self.tray._icon.icon().cacheKey(), normal)
        self.tray.update(TrayState.PROBLEM, "")
        self.assertNotEqual(self.tray._icon.icon().cacheKey(), normal)

    def test_menu(self):
        for action in self.tray._menu.actions():
            action.trigger()
        self.assertEqual(self.requests, ["settings", "test_alarm", "quit"])

    def test_only_a_left_click_opens_the_meetings(self):
        self.tray._icon.activated.emit(QSystemTrayIcon.Context)
        self.assertEqual(self.requests, [])
        self.tray._icon.activated.emit(QSystemTrayIcon.Trigger)
        self.assertEqual(self.requests, ["meetings"])


if __name__ == "__main__":
    unittest.main()
