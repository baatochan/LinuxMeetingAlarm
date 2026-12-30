# SPDX-License-Identifier: MIT
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from meeting_alarm.pipewire import PipeWireError
from meeting_alarm.store import SavedVolume, Store, StoreError
from meeting_alarm.volume import AlarmVolume

from .pipewire import FakePipeWire


class AlarmVolumeTest(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.store = Store(Path(temp_dir.name))
        self.pipewire = FakePipeWire(self)
        self.pipewire.volume = 70

    def create(self, output_name="speakers", percent=100):
        return AlarmVolume(output_name, percent, self.store)

    def test_changes_the_volume_and_puts_it_back(self):
        for percent in (100, 57, 30):
            volume = self.create(percent=percent)
            with self.subTest(percent=percent):
                volume.apply()
                self.assertEqual(self.pipewire.volume, percent)
                volume.restore()
                self.assertEqual(self.pipewire.volume, 70)
                self.assertIsNone(self.store.load_volume())

    def test_volume_is_left_alone_if_turned_off(self):
        self.create(percent=None).apply()
        self.assertEqual(self.pipewire.volume, 70)

    def test_system_default_can_be_changed_too(self):
        volume = self.create(output_name=None)
        volume.apply()
        self.assertEqual(self.pipewire.volume, 100)
        volume.restore()
        self.assertEqual(self.pipewire.volume, 70)

    def test_default_that_replaces_a_missing_output_keeps_its_volume(self):
        self.create(output_name="missing").apply()
        self.assertEqual(self.pipewire.volume, 70)
        self.assertIsNone(self.store.load_volume())

    def test_volume_chosen_during_the_alarm_is_kept(self):
        volume = self.create()
        volume.apply()
        self.pipewire.volume = 40
        volume.restore()
        self.assertEqual(self.pipewire.volume, 40)
        self.pipewire.volume = 100
        volume.restore()
        self.assertEqual(self.pipewire.volume, 100)

    def test_output_that_was_disconnected_during_the_alarm_is_restored_later(self):
        volume = self.create()
        volume.apply()
        self.pipewire.disconnect()
        volume.restore()
        self.assertEqual(self.pipewire.volume, 100)
        self.pipewire.connect()
        volume.restore()
        self.assertEqual(self.pipewire.volume, 70)

    def test_old_volume_comes_back_after_a_crash(self):
        self.create().apply()
        self.create().restore()
        self.assertEqual(self.pipewire.volume, 70)

    def test_alarm_after_a_crash_does_not_forget_the_old_volume(self):
        self.create().apply()
        volume = self.create()
        volume.apply()
        self.assertEqual(self.pipewire.volume, 100)
        volume.restore()
        self.assertEqual(self.pipewire.volume, 70)

    def test_failed_restore_after_a_crash_does_not_forget_the_old_volume(self):
        self.create().apply()
        volume = self.create()
        with patch(
            "meeting_alarm.volume._read_volume", side_effect=PipeWireError("busy")
        ):
            volume.restore()
        with patch.object(volume, "restore"):
            volume.apply()
        volume.restore()
        self.assertEqual(self.pipewire.volume, 70)

    def test_alarm_after_a_crash_uses_the_new_settings(self):
        self.create(percent=100).apply()
        volume = self.create(percent=50)
        volume.apply()
        self.assertEqual(self.pipewire.volume, 50)
        volume.restore()
        self.assertEqual(self.pipewire.volume, 70)

    def test_changed_settings_after_a_crash_do_not_matter(self):
        self.create().apply()
        self.create(output_name="other", percent=50).restore()
        self.assertEqual(self.pipewire.volume, 70)

    def test_old_volume_is_saved_before_the_change(self):
        error = PipeWireError("busy")
        with (
            patch("meeting_alarm.volume._set_volume", side_effect=error),
            self.assertLogs("meeting_alarm.volume", "WARNING"),
        ):
            self.create().apply()
        self.assertEqual(self.store.load_volume(), SavedVolume("speakers", 70, 100))

    def test_works_even_if_the_old_volume_cannot_be_saved(self):
        error = StoreError("disk full")
        volume = self.create()
        with (
            patch.object(self.store, "save_volume", side_effect=error),
            self.assertLogs("meeting_alarm.volume", "WARNING"),
        ):
            volume.apply()
            self.assertEqual(self.pipewire.volume, 100)
            volume.restore()
        self.assertEqual(self.pipewire.volume, 70)

    def test_damaged_file_is_ignored(self):
        error = StoreError("damaged")
        with (
            patch.object(self.store, "load_volume", side_effect=error),
            self.assertLogs("meeting_alarm.volume", "WARNING"),
        ):
            self.create().restore()

    def test_failing_commands_are_not_fatal(self):
        for script in ("exit 1", "echo 'Node not found'", "exec sleep 10"):
            self.pipewire.add_command("wpctl", script)
            with (
                self.subTest(script=script),
                self.assertLogs("meeting_alarm.volume", "WARNING"),
            ):
                self.create().apply()
        self.pipewire.add_command("pw-dump", "exit 1")
        self.create().apply()

    def test_restoring_is_tried_again_after_a_failure(self):
        volume = self.create()
        volume.apply()
        working = (self.pipewire.commands / "wpctl").read_text()
        self.pipewire.add_command("wpctl", "exit 1")
        volume.restore()
        (self.pipewire.commands / "wpctl").write_text(working)
        volume.restore()
        self.assertEqual(self.pipewire.volume, 70)


if __name__ == "__main__":
    unittest.main()
