# SPDX-License-Identifier: MIT
"""The tray icon and its menu."""

import logging
from pathlib import Path

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtGui import QIcon, QPixmap
from PyQt5.QtWidgets import QMenu, QSystemTrayIcon

from ..summary import TrayState

ICONS_DIR = Path(__file__).parent.parent / "assets" / "icons"
ICON_SIZES = (22, 32, 44, 64)
# File name and colour. All colours are readable on both dark and light panels.
ICONS = {
    TrayState.NORMAL: ("bell", "#4d9dff"),
    TrayState.SOON: ("bell-ringing", "#ff9f1c"),
    TrayState.ALARMS_OFF: ("bell-off", "#8a93a3"),
    TrayState.PROBLEM: ("alert-triangle", "#ff4d4d"),
}

logger = logging.getLogger(__name__)


class Tray(QObject):
    """Shows the state of the app and opens everything else."""

    meetings_requested = pyqtSignal()
    settings_requested = pyqtSignal()
    test_alarm_requested = pyqtSignal()
    quit_requested = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self._state: TrayState | None = None
        self._icon = QSystemTrayIcon()
        self._icon.activated.connect(self._on_activated)
        # Qt does not keep the menu alive by itself.
        self._menu = QMenu()
        self._menu.addAction("Settings", self.settings_requested.emit)
        self._menu.addAction("Test alarm", self.test_alarm_requested.emit)
        self._menu.addSeparator()
        self._menu.addAction("Quit", self.quit_requested.emit)
        self._icon.setContextMenu(self._menu)

    def update(self, state: TrayState, text: str) -> None:
        """Show the state, with the text as the tooltip."""
        if state is not self._state:
            self._state = state
            self._icon.setIcon(load_icon(state))
        if text != self._icon.toolTip():
            self._icon.setToolTip(text)
        self._icon.show()

    def hide(self) -> None:
        """Remove the icon from the tray."""
        self._icon.hide()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.Trigger:
            self.meetings_requested.emit()


def load_icon(state: TrayState) -> QIcon:
    """Return the icon for a state."""
    name, color = ICONS[state]
    svg = (ICONS_DIR / f"{name}.svg").read_text(encoding="utf-8")
    svg = svg.replace("currentColor", color)
    icon = QIcon()
    for size in ICON_SIZES:
        # Drawn separately for every size, because scaling would make it blurry.
        sized_svg = svg.replace('width="24"', f'width="{size}"')
        sized_svg = sized_svg.replace('height="24"', f'height="{size}"')
        pixmap = QPixmap()
        if not pixmap.loadFromData(sized_svg.encode(), "SVG"):
            logger.warning("Cannot draw the tray icon. Is libqt5svg5 installed?")
            break
        icon.addPixmap(pixmap)
    return icon
