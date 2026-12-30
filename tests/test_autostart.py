# SPDX-License-Identifier: MIT
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from meeting_alarm.autostart import (
    SERVICE,
    AutostartError,
    service_text,
    turn_off,
    turn_on,
)


class AutostartTest(unittest.TestCase):
    """Replaces systemctl with a script, so the real services stay as they are."""

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.folder = Path(temp_dir.name)
        self.service_file = self.folder / "systemd" / "user" / SERVICE
        self.log = self.folder / "log"
        self.set_systemctl("exit 0")
        environment = patch.dict(
            os.environ,
            {"PATH": f"{self.folder}:/usr/bin:/bin", "XDG_CONFIG_HOME": temp_dir.name},
        )
        environment.start()
        self.addCleanup(environment.stop)

    def set_systemctl(self, script):
        command = self.folder / "systemctl"
        command.write_text(f'#!/bin/sh\necho "$@" >> {self.log}\n{script}\n')
        command.chmod(0o755)

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_turn_on_and_off(self):
        turn_on()
        self.assertEqual(self.service_file.read_text(), service_text())
        turn_off()
        self.assertFalse(self.service_file.exists())
        self.assertEqual(
            self.calls(),
            [
                "--user daemon-reload",
                f"--user enable {SERVICE}",
                f"--user reset-failed {SERVICE}",
                f"--user start {SERVICE}",
                f"--user disable --now {SERVICE}",
                "--user daemon-reload",
            ],
        )

    def test_service_that_has_never_run_can_be_turned_on(self):
        self.set_systemctl('[ "$2" != reset-failed ]')
        turn_on()
        self.assertEqual(self.calls()[-1], f"--user start {SERVICE}")

    def test_turning_off_twice_does_nothing(self):
        turn_off()
        self.assertEqual(self.calls(), [])

    def test_failures_are_reported(self):
        self.set_systemctl("echo broken >&2; exit 1")
        with self.assertRaisesRegex(AutostartError, "broken"):
            turn_on()
        with patch.dict(os.environ, {"PATH": "/nonexistent"}):
            self.assertRaises(AutostartError, turn_on)

    def test_turning_off_can_be_repeated_after_a_failure(self):
        turn_on()
        self.set_systemctl("exit 1")
        self.assertRaises(AutostartError, turn_off)
        self.assertTrue(self.service_file.exists())
        self.set_systemctl("exit 0")
        turn_off()
        self.assertFalse(self.service_file.exists())

    def test_unwritable_folder_is_reported(self):
        self.service_file.parent.parent.write_text("a file where a folder should be")
        self.assertRaises(AutostartError, turn_on)

    def test_paths_are_safe_for_systemd(self):
        with patch("meeting_alarm.autostart.sys.executable", "/a folder/50%/python3"):
            self.assertIn(
                'ExecStart="/a folder/50%%/python3" -m meeting_alarm run\n',
                service_text(),
            )
        folder = Path(__file__).resolve().parents[1]
        self.assertIn(f"WorkingDirectory=-{folder}\n", service_text())


if __name__ == "__main__":
    unittest.main()
