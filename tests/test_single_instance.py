# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from meeting_alarm.single_instance import (
    AlreadyRunningError,
    is_running,
    single_instance,
)


class SingleInstanceTest(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.directory = Path(temp_dir.name) / "state"

    def test_only_one_copy_can_run_at_a_time(self):
        with (
            single_instance(self.directory),
            self.assertRaises(AlreadyRunningError),
            single_instance(self.directory),
        ):
            self.fail("ran twice")
        with single_instance(self.directory):
            pass

    def test_is_running(self):
        self.assertFalse(is_running(self.directory))
        with single_instance(self.directory):
            self.assertTrue(is_running(self.directory))
        self.assertFalse(is_running(self.directory))

    def test_app_runs_even_if_the_check_is_impossible(self):
        no_locks = OSError("No locks available")
        with (
            patch("meeting_alarm.single_instance.fcntl.flock", side_effect=no_locks),
            self.assertLogs("meeting_alarm.single_instance", "WARNING"),
        ):
            self.assertFalse(is_running(self.directory))
        file = self.directory / "file"
        file.write_text("a file where the folder should be")
        with self.assertLogs("meeting_alarm.single_instance", "WARNING"):
            self.assertFalse(is_running(file))


if __name__ == "__main__":
    unittest.main()
