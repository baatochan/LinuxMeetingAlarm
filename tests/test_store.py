# SPDX-License-Identifier: MIT
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from meeting_alarm.rules import Choices, EventChoice
from meeting_alarm.store import SavedCalendar, Store, StoreError

from .examples import NOW, example_meeting


class StoreTest(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.directory = Path(temp_dir.name) / "state"
        self.store = Store(self.directory)

    def test_calendar_is_unchanged_after_saving_and_loading(self):
        meeting = example_meeting(
            title="Przykładowe spotkanie",
            series_id="series-1",
            join_url="https://example.com/join",
        )
        calendar = SavedCalendar(fetched_at=NOW, meetings=[meeting])
        self.store.save_calendar(calendar)
        self.assertEqual(self.store.load_calendar(), calendar)

    def test_choices_are_unchanged_after_saving_and_loading(self):
        choices = Choices(
            events={"event-1": EventChoice.SKIP, "event-2": EventChoice.ALWAYS_RING},
            muted_series={"series-1", "series-2"},
        )
        self.store.save_choices(choices)
        self.assertEqual(self.store.load_choices(), choices)

    def test_nothing_saved_yet(self):
        self.assertIsNone(self.store.load_calendar())
        self.assertEqual(self.store.load_choices(), Choices())

    def test_only_the_user_can_read_the_files(self):
        self.store.save_choices(Choices())
        [saved_file] = self.directory.iterdir()
        self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(saved_file.stat().st_mode), 0o600)

    def test_damaged_files_are_reported(self):
        self.directory.mkdir()
        damaged_items = (
            '{"fetched_at": "2030-01-07T08:00:00+00:00", "meetings": [{"id": "1"}],'
            ' "events": {"event-1": "unknown choice"}, "muted_series": []}'
        )
        for content in ("{", "[]", "{}", '{"events": []}', damaged_items):
            (self.directory / "calendar.json").write_text(content)
            (self.directory / "choices.json").write_text(content)
            with self.subTest(content=content):
                with self.assertRaises(StoreError):
                    self.store.load_calendar()
                with self.assertRaises(StoreError):
                    self.store.load_choices()

    def test_interrupted_write_keeps_the_previous_file(self):
        choices = Choices(muted_series={"series-1"})
        self.store.save_choices(choices)

        def write_half(_data, file, **_options):
            file.write('{"events"')
            raise OSError("disk full")

        with (
            patch("meeting_alarm.store.json.dump", write_half),
            self.assertRaises(StoreError),
        ):
            self.store.save_choices(Choices())
        self.assertEqual(self.store.load_choices(), choices)
        self.assertEqual(len(list(self.directory.iterdir())), 1)

    def test_failed_write_is_reported(self):
        self.directory.write_text("a file where the folder should be")
        with self.assertRaises(StoreError):
            self.store.save_choices(Choices())


if __name__ == "__main__":
    unittest.main()
