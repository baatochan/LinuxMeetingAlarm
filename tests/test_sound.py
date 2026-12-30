# SPDX-License-Identifier: MIT
import os
import unittest
from unittest.mock import Mock, patch

from meeting_alarm.config import ALARM_SOUNDS
from meeting_alarm.sound import SOUNDS_DIR, LoopingSound

from .pipewire import FakePipeWire
from .qt import wait_until


class LoopingSoundTest(unittest.TestCase):
    def setUp(self):
        self.pipewire = FakePipeWire(self)
        self.plays = self.pipewire.plays
        self.volume = Mock()

    def start_sound(self, output_name="speakers"):
        sound = LoopingSound("Beep", output_name, self.volume)
        self.addCleanup(sound.stop)
        sound.start()
        return sound

    def test_every_sound_is_included(self):
        for name in ALARM_SOUNDS:
            with self.subTest(name=name):
                self.assertTrue((SOUNDS_DIR / f"{name}.ogg").is_file())

    def test_repeats_on_the_chosen_output_until_stopped(self):
        self.pipewire.set_player("exit 0")
        sound = self.start_sound()
        self.assertTrue(wait_until(lambda: len(self.plays()) >= 3))
        self.assertEqual(
            self.plays()[0], f"--target speakers {SOUNDS_DIR / 'Beep.ogg'}"
        )
        self.assertIsNone(sound.problem)

        sound.stop()
        count = len(self.plays())
        self.assertFalse(wait_until(lambda: len(self.plays()) > count, timeout=0.2))

    def test_system_default_needs_no_target(self):
        self.start_sound(output_name=None)
        self.assertTrue(wait_until(self.plays))
        self.assertEqual(self.plays()[0], str(SOUNDS_DIR / "Beep.ogg"))

    def test_starting_twice_plays_only_once_at_a_time(self):
        sound = self.start_sound()
        sound.start()
        self.assertTrue(wait_until(self.plays))
        self.assertFalse(wait_until(lambda: len(self.plays()) > 1, timeout=0.2))
        self.volume.apply.assert_called_once()

    def test_volume_is_put_back_after_the_sound_has_stopped(self):
        sound = self.start_sound()
        self.volume.restore.assert_not_called()
        self.volume.restore.side_effect = lambda: self.assertFalse(
            sound._player.state(), "still playing"
        )
        sound.stop()
        self.volume.restore.assert_called_once()

    def test_can_start_again_right_after_stopping(self):
        sound = self.start_sound()
        self.assertTrue(wait_until(self.plays))
        sound.stop()
        sound.start()
        self.assertTrue(wait_until(lambda: len(self.plays()) == 2, timeout=0.5))
        self.assertIsNone(sound.problem)

    def test_failed_player_is_reported_and_tried_again(self):
        self.pipewire.set_player("exit 1")
        with patch("meeting_alarm.sound.RETRY_DELAY_MS", 10):
            sound = self.start_sound()
        self.assertTrue(wait_until(lambda: sound.problem is not None))
        self.assertIn("cannot be played", sound.problem)
        self.assertTrue(wait_until(lambda: len(self.plays()) >= 2))

    def test_failure_stays_visible_until_the_sound_plays_again(self):
        self.pipewire.set_player("exit 1")
        with patch("meeting_alarm.sound.RETRY_DELAY_MS", 10):
            sound = self.start_sound()
        self.assertTrue(wait_until(lambda: sound.problem is not None))
        self.assertFalse(wait_until(lambda: sound.problem is None, timeout=0.1))
        self.pipewire.set_player("exit 0")
        self.assertTrue(wait_until(lambda: sound.problem is None))

    def test_stuck_player_is_replaced(self):
        with (
            patch("meeting_alarm.sound.PLAYER_TIMEOUT_MS", 100),
            patch("meeting_alarm.sound.RETRY_DELAY_MS", 10),
        ):
            self.start_sound()
        self.assertTrue(wait_until(lambda: len(self.plays()) >= 2))

    def test_missing_player_is_reported(self):
        with patch.dict(os.environ, {"PATH": "/nonexistent"}):
            sound = self.start_sound()
            reported = wait_until(lambda: "cannot be played" in (sound.problem or ""))
        self.assertTrue(reported)

    def test_unknown_outputs_do_not_stop_the_sound(self):
        unusual_output = (
            """echo '[{"info": {"props": {"media.class": "Audio/Sink"}}}]'"""
        )
        scripts = ("exit 1", "echo '[1]'", "exec sleep 10", unusual_output)
        for count, script in enumerate(scripts, 1):
            self.pipewire.add_command("pw-dump", script)
            with self.subTest(script=script):
                sound = self.start_sound()
                self.assertTrue(wait_until(lambda n=count: len(self.plays()) == n))
                self.assertRegex(sound.problem, "Cannot|Unexpected")


if __name__ == "__main__":
    unittest.main()
