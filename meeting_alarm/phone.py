# SPDX-License-Identifier: MIT
"""Rings the user's phone through KDE Connect."""

import time
from dataclasses import dataclass
from typing import Any

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtDBus import (
    QDBus,
    QDBusConnection,
    QDBusMessage,
    QDBusPendingCallWatcher,
    QDBusPendingReply,
)

from .scheduler import Alarm

RING_AFTER_SECONDS = 30
SERVICE = "org.kde.kdeconnect"
ROOT_PATH = "/modules/kdeconnect"
SEND_TIMEOUT_MS = 5000
# Short, because the whole app, including the alarms, stands still while it waits.
LIST_TIMEOUT_MS = 500


class PhoneError(Exception):
    """KDE Connect did not answer."""


@dataclass(frozen=True)
class Phone:
    """A device that is paired in KDE Connect."""

    id: str
    name: str
    reachable: bool


def list_phones() -> list[Phone]:
    """Return the paired devices, sorted by name."""
    only_paired = True
    names: dict[str, str] = _ask_daemon("deviceNames", False, only_paired)
    reachable: list[str] = _ask_daemon("devices", True, only_paired)
    phones = [Phone(id_, name, id_ in reachable) for id_, name in names.items()]
    return sorted(phones, key=lambda phone: phone.name)


class PhoneRinger(QObject):
    """Rings the phone if nobody reacts to an alarm on the PC."""

    # The value explains why the phone could not be rung, or is None if it rings.
    finished = pyqtSignal(object)

    def __init__(self, device_id: str | None) -> None:
        super().__init__()
        # None turns the ringing for alarms off.
        self.device_id = device_id
        self.problem: str | None = None
        self._alarm_key: object = None
        self._ring_at: float | None = None
        self._rang_for: set[object] = set()

    def follow(self, alarm: Alarm | None) -> None:
        """Ring if this alarm has been open for too long. Has to be called regularly."""
        # A new title must not make the phone ring again.
        key = alarm and (alarm.meeting.id, alarm.stage_index, alarm.rings_at)
        if key != self._alarm_key:
            self._alarm_key = key
            self.problem = None
            self._ring_at = time.monotonic() + RING_AFTER_SECONDS
        if self.device_id is None:
            self.problem = None
            return
        # KDE Connect cannot stop the ringing, so once is enough. The same alarm can
        # come back after a more urgent one was shown in between.
        if alarm is None or self._ring_at is None or key in self._rang_for:
            return
        if time.monotonic() >= self._ring_at:
            # Nothing more happens until the result is known.
            self._ring_at = None
            start = alarm.meeting.start.astimezone()
            message = f"{start:%H:%M} {alarm.meeting.title}"
            self.ring(self.device_id, message, alarm_key=key)

    def ring(self, device_id: str, message: str, alarm_key: object = None) -> None:
        """Ring a phone and show a message on it."""
        self._send(device_id, "ping", "sendPing", message)
        watcher = self._send(device_id, "findmyphone", "ring")
        watcher.finished.connect(lambda: self._on_finished(watcher, alarm_key))

    def _send(
        self, device_id: str, plugin: str, method: str, *arguments: str
    ) -> QDBusPendingCallWatcher:
        message = QDBusMessage.createMethodCall(
            SERVICE,
            f"{ROOT_PATH}/devices/{device_id}/{plugin}",
            f"{SERVICE}.device.{plugin}",
            method,
        )
        message.setArguments(list(arguments))
        call = QDBusConnection.sessionBus().asyncCall(message, SEND_TIMEOUT_MS)
        watcher = QDBusPendingCallWatcher(call, self)
        watcher.finished.connect(watcher.deleteLater)
        return watcher

    def _on_finished(self, watcher: QDBusPendingCallWatcher, alarm_key: object) -> None:
        problem = None
        if QDBusPendingReply(watcher).isError():
            problem = "Your phone could not be rung. Is it connected to KDE Connect?"
        elif alarm_key:
            self._rang_for.add(alarm_key)
        # The answer can be so late that another alarm is open by now. A test from the
        # settings has no alarm.
        if alarm_key and alarm_key == self._alarm_key:
            self.problem = problem
            if problem:
                self._ring_at = time.monotonic() + RING_AFTER_SECONDS
        self.finished.emit(problem)


def _ask_daemon(method: str, *arguments: bool) -> Any:
    message = QDBusMessage.createMethodCall(
        SERVICE, ROOT_PATH, f"{SERVICE}.daemon", method
    )
    message.setArguments(list(arguments))
    answer = QDBusConnection.sessionBus().call(message, QDBus.Block, LIST_TIMEOUT_MS)
    if answer.type() != QDBusMessage.ReplyMessage:
        raise PhoneError("KDE Connect does not answer. Is it installed and running?")
    return answer.arguments()[0]
