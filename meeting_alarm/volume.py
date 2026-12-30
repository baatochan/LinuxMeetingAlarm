# SPDX-License-Identifier: MIT
"""Changes the speaker volume while an alarm rings."""

import logging
import os
import subprocess

from .outputs import Output, SoundError, list_outputs
from .store import SavedVolume, Store, StoreError

# Short, because the alarm window cannot react while it waits.
WPCTL_TIMEOUT_SECONDS = 0.5

logger = logging.getLogger(__name__)


class AlarmVolume:
    """Sets the alarm volume, and puts the user's own volume back afterwards.

    Only speakers that the user chose for the alarm are changed. The alarm volume
    could hurt someone who is wearing headphones.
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
        if self._percent is None or self._output_name is None:
            return
        if self._saved and self._saved.output_name == self._output_name:
            # Still at the alarm volume after a crash. Saving that as the user's own
            # volume would lose the real one.
            return
        speakers = _find_speakers(self._output_name)
        if speakers is None:
            return
        try:
            before = _read_volume(speakers)
            # Saved before the change, so that a crash cannot lose the old volume.
            self._save(SavedVolume(speakers.name, before, self._percent))
            _set_volume(speakers, self._percent)
        except SoundError as exc:
            logger.warning("%s", exc)

    def restore(self) -> None:
        """Put the old volume back, or do nothing if it was not changed.

        It has to be called again later if the speakers are not in use right now,
        for example because headphones were plugged in during the alarm.
        """
        if self._saved is None:
            return
        speakers = _find_speakers(self._saved.output_name)
        if speakers is None:
            return
        try:
            # A different volume means that the user changed it during the alarm.
            if _read_volume(speakers) == self._saved.during_alarm:
                _set_volume(speakers, self._saved.before_alarm)
        except SoundError:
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


def _find_speakers(output_name: str) -> Output | None:
    try:
        outputs = list_outputs()
    except SoundError:
        return None
    for output in outputs:
        if output.name == output_name and output.is_speaker:
            return output
    return None


def _read_volume(output: Output) -> int:
    answer = _run_wpctl("get-volume", str(output.id))
    try:
        # The answer looks like "Volume: 0.70", with " [MUTED]" at the end if muted.
        return round(float(answer.split()[1]) * 100)
    except (IndexError, ValueError) as exc:
        raise SoundError(f"Unexpected answer from wpctl: {answer!r}") from exc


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
        raise SoundError(f"Cannot use the speaker volume: {exc!r}") from exc
    return result.stdout
