# SPDX-License-Identifier: MIT
"""Notices when the user joins a call in the browser where Teams runs."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from .browsers import Browser
from .pipewire import PipeWireError, properties_of, read_objects

# Switching to another headset can close the microphone for a moment. That must not
# look like leaving the call and joining a new one. The same limit applies to the time
# between two checks, which can be longer than usual if the PC was asleep. Otherwise a
# call that never stopped would look new after a gap.
LONGEST_INTERRUPTION = timedelta(seconds=3)


@dataclass(frozen=True)
class Call:
    """The call that the user is in."""

    # None if the call was already running when checking began or went on after a gap.
    joined_at: datetime | None


class CallDetector:
    """Follows the current call. Has to be asked regularly."""

    def __init__(self, browser: Browser) -> None:
        self._browser = browser
        self._checked_at: datetime | None = None
        self._last_in_call_at: datetime | None = None
        self._joined_at: datetime | None = None

    def check(self, now: datetime) -> Call | None:
        """Return the current call, also during a short interruption."""
        try:
            in_call = is_in_call(self._browser)
        except PipeWireError:
            # Not reported, because the sound of the alarm has the same problem and
            # reports it.
            pass
        else:
            self._update(in_call, now)
        if _is_recent(self._last_in_call_at, now):
            return Call(self._joined_at)
        return None

    def _update(self, in_call: bool, now: datetime) -> None:
        was_watching = _is_recent(self._checked_at, now)
        self._checked_at = now
        if not in_call:
            return
        if not was_watching:
            self._joined_at = None
        elif not _is_recent(self._last_in_call_at, now):
            self._joined_at = now
        self._last_in_call_at = now


def is_in_call(browser: Browser) -> bool:
    """Return whether the browser is using a microphone."""
    streams = [properties_of(item) for item in read_objects()]
    return any(
        stream.get("media.class") == "Stream/Input/Audio"
        and stream.get("application.process.binary") in browser.process_names
        for stream in streams
    )


def _is_recent(moment: datetime | None, now: datetime) -> bool:
    return moment is not None and now - moment <= LONGEST_INTERRUPTION
