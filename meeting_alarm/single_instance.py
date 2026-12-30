# SPDX-License-Identifier: MIT
"""Makes sure that the app runs only once, or every alarm would ring twice."""

import fcntl
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)


class AlreadyRunningError(Exception):
    """Another copy of the app is running."""


@contextmanager
def single_instance(directory: Path) -> Iterator[None]:
    """Keep other copies of the app from running at the same time."""
    lock_file = None
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        # The system releases the lock by itself if the app crashes.
        lock_file = open(directory / "lock", "w", encoding="utf-8")  # noqa: SIM115
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        if lock_file:
            lock_file.close()
        raise AlreadyRunningError("Meeting Alarm is already running.") from None
    except OSError as exc:
        # Ringing twice is better than not at all.
        logger.warning("Cannot check whether the app is already running: %s", exc)
    try:
        yield
    finally:
        if lock_file:
            lock_file.close()


def is_running(directory: Path) -> bool:
    """Return whether the app is running at the moment."""
    try:
        with single_instance(directory):
            return False
    except AlreadyRunningError:
        return True
