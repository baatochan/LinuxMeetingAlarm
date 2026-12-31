# SPDX-License-Identifier: MIT
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from meeting_alarm.config import (
    DEFAULT_STAGES,
    Config,
    ConfigError,
    LastAlarm,
    PhoneSettings,
    Stage,
    config_path,
    load_config,
    save_config,
)


class LoadConfigTest(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        environment = patch.dict(os.environ, {"XDG_CONFIG_HOME": temp_dir.name})
        environment.start()
        self.addCleanup(environment.stop)

    def write_config(self, content):
        config_path().parent.mkdir(exist_ok=True)
        config_path().write_text(content)

    def test_home_folder_is_expanded(self):
        self.write_config('{"calendar_client": "~/client/server.py"}')
        expected = Path.home() / "client" / "server.py"
        self.assertEqual(load_config().calendar_client, expected)

    def test_unknown_home_folder_is_left_as_it_is(self):
        self.write_config('{"calendar_client": "~no-such-user/server.py"}')
        self.assertEqual(load_config().calendar_client, Path("~no-such-user/server.py"))

    def test_defaults(self):
        self.write_config('{"calendar_client": "server.py"}')
        config = load_config()
        self.assertEqual(
            config.stages, (Stage(True, 10), Stage(True, 2), Stage(True, 0))
        )
        self.assertEqual(config.last_alarm, LastAlarm(True, 2))
        self.assertEqual(config.teams_browser, "Edge")
        self.assertIsNone(config.sound_output)
        self.assertEqual(config.alarm_sound, "Platinum")
        self.assertEqual(config.alarm_volume, 100)
        self.assertEqual(config.phone, PhoneSettings(False, None))

    def write_stages(self, *stages):
        self.write_config(json.dumps({"calendar_client": "x", "stages": stages}))

    def test_own_stages_and_sound_output(self):
        stages = [
            {"enabled": False, "minutes_before": 15},
            {"enabled": True, "minutes_before": 5},
            {"enabled": True, "minutes_before": 0},
        ]
        self.write_config(
            json.dumps(
                {
                    "calendar_client": "server.py",
                    "stages": stages,
                    "sound_output": "speakers",
                }
            )
        )
        config = load_config()
        self.assertEqual(
            config.stages, (Stage(False, 15), Stage(True, 5), Stage(True, 0))
        )
        self.assertEqual(config.sound_output, "speakers")

    def test_invalid_stages(self):
        valid = {"enabled": True, "minutes_before": 5}
        invalid_stages = (
            {},
            [],
            {"enabled": 1, "minutes_before": 5},
            {"enabled": True, "minutes_before": -1},
            {"enabled": True, "minutes_before": "5"},
            {"enabled": True, "minutes_before": True},
        )
        for invalid in invalid_stages:
            self.write_stages(valid, valid, invalid)
            with self.subTest(invalid=invalid), self.assertRaises(ConfigError):
                load_config()

    def test_too_early_stages_are_moved_to_the_limit(self):
        self.write_stages(
            {"enabled": True, "minutes_before": 1440},
            {"enabled": True, "minutes_before": 91},
            {"enabled": True, "minutes_before": 90},
        )
        self.assertEqual(load_config().stages, (Stage(True, 90),) * 3)

    def test_invalid_last_alarm(self):
        invalid_values = (
            [],
            {},
            {"enabled": 1, "minutes_after": 2},
            {"enabled": True, "minutes_after": 0},
            {"enabled": True, "minutes_after": 61},
            {"enabled": True, "minutes_after": True},
        )
        for value in invalid_values:
            self.write_config(json.dumps({"calendar_client": "x", "last_alarm": value}))
            with self.subTest(value=value), self.assertRaises(ConfigError):
                load_config()

    def test_any_alarm_enabled(self):
        off = (Stage(False, 0),) * 3
        for stages, last, expected in (
            (off, False, False),
            (off, True, True),
            (DEFAULT_STAGES, False, True),
        ):
            config = Config(Path("x"), stages, LastAlarm(last, 2))
            with self.subTest(stages=stages, last=last):
                self.assertEqual(config.any_alarm_enabled, expected)

    def test_wrong_number_of_stages(self):
        for count in (0, len(DEFAULT_STAGES) + 1):
            self.write_stages(*[{"enabled": True, "minutes_before": 5}] * count)
            with self.subTest(count=count), self.assertRaises(ConfigError):
                load_config()

    def write_setting(self, name, value):
        self.write_config(json.dumps({"calendar_client": "x", name: value}))

    def test_own_alarm_sound_and_volume(self):
        self.write_setting("alarm_sound", "Krypton")
        self.assertEqual(load_config().alarm_sound, "Krypton")
        for volume in (1, 100, None):
            self.write_setting("alarm_volume", volume)
            with self.subTest(volume=volume):
                self.assertEqual(load_config().alarm_volume, volume)

    def test_invalid_sound_settings(self):
        invalid_settings = [
            ("sound_output", 1),
            ("alarm_sound", "../other"),
            ("alarm_sound", None),
            ("alarm_volume", 0),
            ("alarm_volume", 101),
            ("alarm_volume", 50.5),
            ("alarm_volume", True),
            ("teams_browser", "Other"),
            ("teams_browser", ["Edge"]),
            ("phone", None),
            ("phone", {}),
            ("phone", {"enabled": 1, "device_id": "x"}),
            ("phone", {"enabled": True, "device_id": None}),
            ("phone", {"enabled": False, "device_id": ""}),
            ("phone", {"enabled": False, "device_id": 5}),
        ]
        for name, value in invalid_settings:
            self.write_setting(name, value)
            with self.subTest(name=name, value=value), self.assertRaises(ConfigError):
                load_config()

    def test_saved_settings_can_be_loaded_again(self):
        self.write_config('{"calendar_client": "~/server.py", "other": [1]}')
        config = Config(
            calendar_client=Path.home() / "server.py",
            stages=(Stage(False, 30), Stage(True, 5), Stage(True, 0)),
            last_alarm=LastAlarm(False, 7),
            teams_browser="Firefox",
            sound_output="speakers",
            alarm_sound="Oxygen",
            alarm_volume=None,
            phone=PhoneSettings(True, "phone-1"),
        )
        save_config(config)
        self.assertEqual(load_config(), config)

    def test_saving_keeps_everything_else_in_the_file(self):
        self.write_config('{"calendar_client": "~/server.py", "other": [1]}')
        save_config(Config(calendar_client=Path("/changed")))
        saved = json.loads(config_path().read_text())
        self.assertEqual(saved["calendar_client"], "~/server.py")
        self.assertEqual(saved["other"], [1])

    def test_failed_save_is_reported(self):
        config = Config(calendar_client=Path("server.py"))
        with self.assertRaises(ConfigError):
            save_config(config)
        self.write_config("{}")
        with (
            patch("meeting_alarm.config.write_json", side_effect=OSError("full")),
            self.assertRaises(ConfigError),
        ):
            save_config(config)

    def test_missing_file(self):
        with self.assertRaises(ConfigError):
            load_config()

    def test_invalid_content(self):
        for content in ("{", "[]", "{}", '{"calendar_client": ""}'):
            self.write_config(content)
            with self.subTest(content=content), self.assertRaises(ConfigError):
                load_config()


if __name__ == "__main__":
    unittest.main()
