# SPDX-License-Identifier: MIT
import json
import unittest

from meeting_alarm.pipewire import parse_objects


class ParseObjectsTest(unittest.TestCase):
    def parse(self, *lists):
        return parse_objects("\n".join(json.dumps(item, indent=2) for item in lists))

    def test_single_list(self):
        objects = [{"id": 1, "info": {}}, {"id": 2, "info": {}}]
        self.assertEqual(self.parse(objects), objects)

    def test_later_lists_replace_what_has_changed(self):
        objects = self.parse(
            [{"id": 1, "info": "old"}, {"id": 2, "info": "same"}],
            [{"id": 1, "info": "new"}],
            [{"id": 3, "info": "added"}],
        )
        self.assertEqual(
            {item["id"]: item["info"] for item in objects},
            {1: "new", 2: "same", 3: "added"},
        )

    def test_unexpected_text(self):
        for text in ("{", "{}", "[1]", "[] {}", "[] x"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_objects(text)


if __name__ == "__main__":
    unittest.main()
