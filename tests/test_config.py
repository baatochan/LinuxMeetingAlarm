# SPDX-License-Identifier: MIT
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from meeting_alarm.config import ConfigError, config_path, load_config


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
