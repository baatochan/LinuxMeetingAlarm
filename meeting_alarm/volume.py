# SPDX-License-Identifier: MIT
"""Changes the volume while an alarm rings."""

import logging
import os
import subprocess

from .outputs import Output, list_outputs
from .pipewire import PipeWireError
from .store import SavedVolume, Store, StoreError

# Short, because the alarm window cannot react while it waits.
WPCTL_TIMEOUT_SECONDS = 0.5

logger = logging.getLogger(__name__)


class AlarmVolume:
    """Sets the alarm volume, and puts the user's own volume back afterwards.

    If the chosen output is not connected, the alarm plays on the system default. That
    keeps its own volume, because the user did not choose it for a loud alarm.
    """

    def __init__(
        self, output_name: str | None, percent: int | None, store: Store
    ) -> None:
        self._output_name = output_name
        self._percent = percent
        self._store = store
        # Still there from the last run if the app crashed during an alarm.
        self._saved = self._load()

    def apply(self) -> None:
        """Switch to the alarm volume."""
        self.restore()
        if self._percent is None:
            return
        output = _find_output(self._output_name)
        if output is None:
            return
        if self._saved and self._saved.output_name == output.name:
            # Still at the alarm volume after a crash. Saving that as the user's own
            # volume would lose the real one.
            return
        try:
            before = _read_volume(output)
            # Saved before the change, so that a crash cannot lose the old volume.
            self._save(SavedVolume(output.name, before, self._percent))
            _set_volume(output, self._percent)
        except PipeWireError as exc:
            logger.warning("%s", exc)

    def restore(self) -> None:
        """Put the old volume back, or do nothing if it was not changed.

        It has to be called again later if the output is not connected right now.
        """
        if self._saved is None:
            return
        output = _find_output(self._saved.output_name)
        if output is None:
            return
        try:
            # A different volume means that the user changed it during the alarm.
            if _read_volume(output) == self._saved.during_alarm:
                _set_volume(output, self._saved.before_alarm)
        except PipeWireError:
            return
        self._save(None)

    def _load(self) -> SavedVolume | None:
        try:
            return self._store.load_volume()
        except StoreError as exc:
            logger.warning("%s", exc)
            return None

    def _save(self, volume: SavedVolume | None) -> None:
        self._saved = volume
        try:
            self._store.save_volume(volume)
        except StoreError as exc:
            logger.warning("%s", exc)


def _find_output(name: str | None) -> Output | None:
    """Return the connected output with this name, or the default for None."""
    try:
        outputs = list_outputs()
    except PipeWireError:
        return None
    for output in outputs:
        if output.name == name or (name is None and output.is_default):
            return output
    return None


def _read_volume(output: Output) -> int:
    answer = _run_wpctl("get-volume", str(output.id))
    try:
        # The answer looks like "Volume: 0.70", with " [MUTED]" at the end if muted.
        return round(float(answer.split()[1]) * 100)
    except (IndexError, ValueError) as exc:
        raise PipeWireError(f"Unexpected answer from wpctl: {answer!r}") from exc


def _set_volume(output: Output, percent: int) -> None:
    _run_wpctl("set-volume", str(output.id), f"{percent}%")


def _run_wpctl(*arguments: str) -> str:
    try:
        result = subprocess.run(
            ["wpctl", *arguments],
            capture_output=True,
            check=True,
            text=True,
            timeout=WPCTL_TIMEOUT_SECONDS,
            # Some languages would write the volume with a comma.
            env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise PipeWireError(f"Cannot use the volume: {exc!r}") from exc
    return result.stdout
