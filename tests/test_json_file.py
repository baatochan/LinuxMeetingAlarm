# SPDX-License-Identifier: MIT
import json
import tempfile
import unittest
from pathlib import Path

from meeting_alarm.json_file import write_json


class WriteJsonTest(unittest.TestCase):
    def test_link_keeps_pointing_to_the_changed_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "dotfiles" / "config.json"
            target.parent.mkdir()
            target.write_text("{}")
            link = Path(temp_dir) / "config.json"
            link.symlink_to(target)
            write_json(link, {"new": True})
            self.assertTrue(link.is_symlink())
            self.assertEqual(json.loads(target.read_text()), {"new": True})


if __name__ == "__main__":
    unittest.main()
