# SPDX-License-Identifier: MIT
"""Helpers for tests that need Qt."""

import time

from PyQt5.QtWidgets import QApplication

# Qt allows only one application per process, so all tests share this one.
qt_app = QApplication.instance() or QApplication(["tests"])
# Same as in the real app. Windows from earlier tests could otherwise end a later one.
qt_app.setQuitOnLastWindowClosed(False)


def wait_until(condition, timeout=5.0):
    """Let Qt work until the condition is true, and return whether it became true."""
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        qt_app.processEvents()
        time.sleep(0.005)
    return condition()


def close_windows():
    """Hide every window that a test has left open."""
    for window in qt_app.topLevelWidgets():
        window.hide()
    # Qt still has messages for these windows, and would crash if it delivered them
    # after Python has deleted the windows.
    qt_app.processEvents()
