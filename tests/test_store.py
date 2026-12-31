# SPDX-License-Identifier: MIT
import json
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from meeting_alarm.rules import Choices, EventChoice
from meeting_alarm.scheduler import Handled
from meeting_alarm.store import SavedCalendar, SavedVolume, Store, StoreError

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

    def test_handled_alarms_are_unchanged_after_saving_and_loading(self):
        handled = {
            "event-1": Handled(meeting_start=NOW, until=NOW),
            "event-2": Handled(NOW, NOW, joined_early=True),
        }
        self.store.save_handled(handled)
        self.assertEqual(self.store.load_handled(), handled)

    def test_damaged_choices_survive_the_next_save(self):
        self.directory.mkdir()
        (self.directory / "choices.json").write_text("damaged")
        self.store.set_aside_choices()
        self.store.save_choices(Choices())
        kept = self.directory / "choices.damaged.json"
        self.assertEqual(kept.read_text(), "damaged")
        self.assertEqual(self.store.load_choices(), Choices())

    def test_volume_can_be_saved_and_cleared(self):
        volume = SavedVolume("speakers", before_alarm=70, during_alarm=100)
        self.store.save_volume(volume)
        self.assertEqual(self.store.load_volume(), volume)
        self.store.save_volume(None)
        self.assertIsNone(self.store.load_volume())

    def test_handled_alarms_of_an_older_version_can_be_loaded(self):
        self.store.save_handled({"event-1": Handled(NOW, NOW)})
        file = self.directory / "handled.json"
        data = json.loads(file.read_text())
        del data["event-1"]["joined_early"]
        file.write_text(json.dumps(data))
        self.assertEqual(self.store.load_handled(), {"event-1": Handled(NOW, NOW)})

    def test_nothing_saved_yet(self):
        self.assertIsNone(self.store.load_volume())
        self.assertEqual(self.store.load_handled(), {})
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
            (self.directory / "volume.json").write_text(content)
            # An empty object is valid here, because it means nothing was handled.
            (self.directory / "handled.json").write_text(content.replace("{}", "1"))
            with self.subTest(content=content):
                with self.assertRaises(StoreError):
                    self.store.load_calendar()
                with self.assertRaises(StoreError):
                    self.store.load_choices()
                with self.assertRaises(StoreError):
                    self.store.load_handled()
                with self.assertRaises(StoreError):
                    self.store.load_volume()

    def test_times_without_a_timezone_are_reported(self):
        no_timezone = NOW.replace(tzinfo=None)
        meeting = example_meeting(start=no_timezone)
        self.store.save_calendar(SavedCalendar(fetched_at=NOW, meetings=[meeting]))
        self.store.save_handled({"event-1": Handled(no_timezone, until=NOW)})
        with self.assertRaises(StoreError):
            self.store.load_calendar()
        with self.assertRaises(StoreError):
            self.store.load_handled()

    def test_interrupted_write_keeps_the_previous_file(self):
        choices = Choices(muted_series={"series-1"})
        self.store.save_choices(choices)

        def write_half(_data, file, **_options):
            file.write('{"events"')
            raise OSError("disk full")

        with (
            patch("meeting_alarm.json_file.json.dump", write_half),
            self.assertRaises(StoreError),
        ):
            self.store.save_choices(Choices())
        self.assertEqual(self.store.load_choices(), choices)
        self.assertEqual(len(list(self.directory.iterdir())), 1)

    def test_text_that_cannot_be_saved_is_reported(self):
        half_an_emoji = example_meeting(join_url="https://example.com/\ud83c")
        with self.assertRaises(StoreError):
            self.store.save_calendar(SavedCalendar(NOW, [half_an_emoji]))

    def test_failed_write_is_reported(self):
        self.directory.write_text("a file where the folder should be")
        with self.assertRaises(StoreError):
            self.store.save_choices(Choices())


if __name__ == "__main__":
    unittest.main()
