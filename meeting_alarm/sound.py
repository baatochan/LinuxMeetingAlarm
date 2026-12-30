# SPDX-License-Identifier: MIT
"""Repeats the alarm sound on the output chosen by the user."""

from pathlib import Path

from PyQt5.QtCore import QObject, QProcess, QTimer

from .outputs import SoundError, find_problem, list_outputs
from .volume import AlarmVolume

SOUNDS_DIR = Path(__file__).parent / "assets" / "sounds"
RETRY_DELAY_MS = 1000
# Much longer than any of the sounds, so only a player that is stuck reaches it.
PLAYER_TIMEOUT_MS = 20_000


class LoopingSound(QObject):
    """Repeats the alarm sound until it is stopped."""

    def __init__(
        self, sound_name: str, output_name: str | None, volume: AlarmVolume
    ) -> None:
        super().__init__()
        self.problem: str | None = None
        self._file = SOUNDS_DIR / f"{sound_name}.ogg"
        self._output_name = output_name
        self._volume = volume
        self._playing = False
        self._player_failed = False
        self._player = QProcess(self)
        self._player.finished.connect(self._on_finished)
        self._player.errorOccurred.connect(self._on_error)
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.setInterval(RETRY_DELAY_MS)
        self._retry.timeout.connect(self._play_once)
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.setInterval(PLAYER_TIMEOUT_MS)
        self._timeout.timeout.connect(self._player.kill)

    def start(self) -> None:
        """Start repeating the sound, unless it is already playing."""
        if not self._playing:
            self._playing = True
            self._volume.apply()
            self._play_once()

    def stop(self) -> None:
        """Silence the sound and put the volume back."""
        self._playing = False
        self._player_failed = False
        self.problem = None
        self._retry.stop()
        self._timeout.stop()
        self._player.kill()
        # Without waiting, starting again right away would fail.
        self._player.waitForFinished(1000)
        self._volume.restore()

    def _play_once(self) -> None:
        # A failure stays visible until the sound has really played again.
        if not self._player_failed:
            self._check_output()
        # pw-play uses the system default by itself if the target is not connected.
        target = ["--target", self._output_name] if self._output_name else []
        self._player.start("pw-play", [*target, str(self._file)])
        self._timeout.start()

    def _check_output(self) -> None:
        # Outputs can be unplugged or muted while the alarm rings, so this is checked
        # again for every repeat.
        try:
            self.problem = find_problem(self._output_name, list_outputs())
        except SoundError as exc:
            self.problem = str(exc)

    def _on_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        if not self._playing:
            return
        if exit_status == QProcess.NormalExit and exit_code == 0:
            self._player_failed = False
            self._play_once()
        else:
            self._report_failure()

    def _on_error(self, error: QProcess.ProcessError) -> None:
        # Qt reports every other error through `finished` as well.
        if self._playing and error == QProcess.FailedToStart:
            self._report_failure()

    def _report_failure(self) -> None:
        self._player_failed = True
        self.problem = "The alarm sound cannot be played."
        self._retry.start()
