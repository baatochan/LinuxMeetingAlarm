# SPDX-License-Identifier: MIT
"""Stands in for KDE Connect, so the tests never ring a real phone."""

from unittest.mock import patch

from PyQt5.QtCore import QObject, QTimer, pyqtSignal


class FakeKdeConnect:
    """Answers questions about phones and notes what is sent to them."""

    def __init__(self, test):
        # ID: (name, whether the phone is reachable)
        self.phones = {"phone-1": ("Example phone", True)}
        self.running = True
        self.can_ring = True
        self.sent = []
        self._patch(test, "QDBusConnection").sessionBus.return_value = self
        self._patch(test, "QDBusPendingCallWatcher").side_effect = FakeWatcher
        reply = self._patch(test, "QDBusPendingReply").return_value
        reply.isError.side_effect = lambda: not self.can_ring

    def _patch(self, test, name):
        patcher = patch(f"meeting_alarm.phone.{name}")
        test.addCleanup(patcher.stop)
        return patcher.start()

    def rings(self):
        """Return the IDs of the phones that were rung."""
        return [device for device, method, _ in self.sent if method == "ring"]

    # The next two methods replace those of QDBusConnection, hence their names.

    def call(self, message, _mode, _timeout):
        """Answer a question right away."""
        if not self.running:
            return message.createErrorReply("org.example.Error", "not running")
        assert message.service() == "org.kde.kdeconnect"
        assert message.path() == "/modules/kdeconnect"
        assert message.interface() == "org.kde.kdeconnect.daemon"
        only_reachable, only_paired = message.arguments()
        assert only_paired
        phones = {
            id_: name
            for id_, (name, reachable) in self.phones.items()
            if reachable or not only_reachable
        }
        is_list = message.member() == "devices"
        return message.createReply([list(phones) if is_list else phones])

    def asyncCall(self, message, _timeout):  # noqa: N802
        """Note what is sent to a phone."""
        plugin = {"ring": "findmyphone", "sendPing": "ping"}[message.member()]
        device = message.path().split("/")[4]
        assert message.service() == "org.kde.kdeconnect"
        assert message.path() == f"/modules/kdeconnect/devices/{device}/{plugin}"
        assert message.interface() == f"org.kde.kdeconnect.device.{plugin}"
        self.sent.append((device, message.member(), message.arguments()))


class FakeWatcher(QObject):
    """Reports that a call is finished a moment later, like the real one."""

    finished = pyqtSignal()

    def __init__(self, _call, parent):
        super().__init__(parent)
        QTimer.singleShot(0, self.finished.emit)
