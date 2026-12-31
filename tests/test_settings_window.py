# SPDX-License-Identifier: MIT
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from PyQt5.QtCore import QEvent
from PyQt5.QtWidgets import QFormLayout

from meeting_alarm.config import Config, LastAlarm, PhoneSettings, Stage
from meeting_alarm.ui.settings_window import SettingsWindow

from .kdeconnect import FakeKdeConnect
from .pipewire import FakePipeWire
from .qt import close_windows, qt_app

CONFIG = Config(
    Path("server.py"),
    stages=(Stage(True, 15), Stage(False, 5), Stage(True, 0)),
    teams_browser="Chrome",
    sound_output="speakers",
    alarm_sound="Krypton",
    alarm_volume=80,
)


class SettingsWindowTest(unittest.TestCase):
    def setUp(self):
        self.pipewire = FakePipeWire(self)
        self.kdeconnect = FakeKdeConnect(self)
        self.addCleanup(close_windows)
        self.open_with(CONFIG)

    def open_with(self, config):
        close_windows()
        self.window = SettingsWindow(config)
        self.changes = []
        self.window.config_changed.connect(self.changes.append)
        self.window.show()

    def outputs(self):
        output = self.window._output
        return [output.itemText(index) for index in range(output.count())]

    def test_opening_shows_the_settings_and_changes_nothing(self):
        for config in (CONFIG, Config(Path("server.py"), alarm_volume=None)):
            self.open_with(config)
            self.window._apply()
            self.assertEqual(self.changes, [])

    def test_alarm_times(self):
        enabled, minutes = self.window._stage_inputs[1]
        self.assertFalse(minutes.isEnabled())
        enabled.click()
        self.assertTrue(minutes.isEnabled())
        minutes.setValue(7)
        stages = (Stage(True, 15), Stage(True, 7), Stage(True, 0))
        self.assertEqual(self.changes[-1], replace(CONFIG, stages=stages))

    def test_last_alarm(self):
        self.window._last_minutes.setValue(4)
        self.assertEqual(self.changes[-1].last_alarm, LastAlarm(True, 4))
        self.window._last_enabled.click()
        self.assertEqual(self.changes[-1].last_alarm, LastAlarm(False, 4))
        self.assertFalse(self.window._last_minutes.isEnabled())

    def test_browser(self):
        self.window._browser.setCurrentText("Firefox")
        self.assertEqual(self.changes, [replace(CONFIG, teams_browser="Firefox")])

    def test_warns_if_all_alarms_are_off(self):
        self.assertFalse(self.window._times_note.isVisible())
        self.window._stage_inputs[0][0].click()
        self.window._stage_inputs[2][0].click()
        self.assertFalse(self.window._times_note.isVisible())
        self.window._last_enabled.click()
        self.assertTrue(self.window._times_note.isVisible())

    def test_sound(self):
        self.window._sound.setCurrentText("Oxygen")
        self.assertEqual(self.changes, [replace(CONFIG, alarm_sound="Oxygen")])

    def test_volume(self):
        self.window._volume.setValue(50)
        self.assertEqual(self.changes[-1], replace(CONFIG, alarm_volume=50))
        self.assertEqual(self.window._volume_text.text(), "50%")
        self.window._change_volume.click()
        self.assertEqual(self.changes[-1], replace(CONFIG, alarm_volume=None))
        self.assertFalse(self.window._volume.isEnabled())
        self.window._change_volume.click()
        self.assertEqual(self.changes[-1], replace(CONFIG, alarm_volume=50))

    def test_volume_can_be_changed_for_every_output(self):
        self.window._output.setCurrentIndex(0)
        self.assertEqual(self.changes, [replace(CONFIG, sound_output=None)])
        self.assertTrue(self.window._change_volume.isEnabled())
        self.assertTrue(self.window._volume.isEnabled())

    def test_notes_use_the_whole_width_in_kde(self):
        for form in self.window.findChildren(QFormLayout):
            form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        self.window.show_sound_problem("Short note.")
        self.window.show_phone_result("Short note.")
        qt_app.processEvents()
        for note in (self.window._output_note, self.window._phone_note):
            self.assertGreater(note.width(), self.window.width() / 2)

    def test_window_is_high_enough_without_any_note(self):
        qt_app.processEvents()
        self.assertFalse(self.window._output_note.isVisible())
        self.assertGreaterEqual(
            self.window.height(), self.window.layout().totalSizeHint().height()
        )

    def test_window_shrinks_when_a_note_disappears(self):
        height = self.window.height()
        self.window.show_sound_problem("A problem that needs a note. " * 5)
        self.assertGreater(self.window.height(), height)
        self.window.show_sound_problem(None)
        self.assertEqual(self.window.height(), height)

    def test_typing_a_number_is_applied_only_when_it_is_complete(self):
        _, minutes = self.window._stage_inputs[0]
        minutes.lineEdit().setText("4")
        self.assertEqual(self.changes, [])
        minutes.lineEdit().setText("45")
        minutes.interpretText()
        self.assertEqual([c.stages[0].minutes_before for c in self.changes], [45])

    def test_moving_the_slider_shows_the_number_before_it_is_applied(self):
        self.window._volume.setSliderDown(True)
        self.window._volume.setSliderPosition(30)
        self.assertEqual(self.window._volume_text.text(), "30%")
        self.assertEqual(self.changes, [])
        self.window._volume.setSliderDown(False)
        self.assertEqual(self.changes, [replace(CONFIG, alarm_volume=30)])

    def test_new_output_appears_when_the_user_comes_back(self):
        self.pipewire.disconnect()
        self.open_with(CONFIG)
        self.pipewire.connect()
        with patch.object(self.window, "isActiveWindow", return_value=True):
            qt_app.sendEvent(self.window, QEvent(QEvent.ActivationChange))
        self.assertEqual(self.outputs(), ["System default", "The speakers"])

    def test_problem_of_the_sound_test_is_shown_until_it_ends(self):
        self.window._test_button.click()
        self.window.show_sound_problem("Cannot be played.")
        self.assertTrue(self.window._output_note.isVisible())
        self.assertEqual(self.window._output_note.text(), "Cannot be played.")
        self.window._test_button.click()
        self.assertFalse(self.window._output_note.isVisible())

    def test_notes_are_never_cut_off(self):
        self.pipewire.disconnect()
        self.kdeconnect.phones = {}
        self.open_with(CONFIG)
        for enabled, _ in self.window._stage_inputs:
            enabled.setChecked(False)
        self.window._last_enabled.setChecked(False)
        qt_app.processEvents()
        for note in (
            self.window._times_note,
            self.window._last_alarm_note,
            self.window._output_note,
            self.window._phone_note,
        ):
            with self.subTest(note=note.text()):
                self.assertTrue(note.isVisible())
                needed = note.heightForWidth(note.width())
                self.assertGreaterEqual(note.height(), needed)

    def test_missing_output_stays_chosen_with_a_warning(self):
        self.pipewire.disconnect()
        self.open_with(CONFIG)
        self.assertEqual(self.outputs(), ["System default", "speakers (not connected)"])
        self.assertEqual(self.window._output.currentData(), "speakers")
        self.assertIn("not connected", self.window._output_note.text())
        self.assertEqual(self.changes, [])

    def test_newly_connected_output_appears_when_the_window_opens_again(self):
        self.pipewire.disconnect()
        self.open_with(CONFIG)
        self.window.hide()
        self.pipewire.connect()
        self.window.show()
        self.assertEqual(self.outputs(), ["System default", "The speakers"])
        self.assertFalse(self.window._output_note.isVisible())
        self.assertEqual(self.changes, [])

    def test_works_without_pipewire(self):
        self.pipewire.add_command("pw-dump", "exit 1")
        self.open_with(CONFIG)
        self.assertEqual(self.window._output.currentData(), "speakers")
        self.assertEqual(self.outputs(), ["System default", "speakers"])
        self.assertIn("Cannot ask PipeWire", self.window._output_note.text())

    def test_sound_test_ends_when_the_window_is_closed(self):
        toggles = []
        self.window.sound_test_toggled.connect(
            lambda: toggles.append(self.window.is_testing_sound)
        )
        self.window._test_button.click()
        self.assertEqual(self.window._test_button.text(), "Stop the sound")
        self.window.close()
        self.assertEqual(self.window._test_button.text(), "Test the sound")
        self.assertEqual(toggles, [True, False])

    def phones(self):
        phone = self.window._phone
        return [phone.itemText(index) for index in range(phone.count())]

    def test_phone_has_to_be_chosen_before_it_can_ring(self):
        self.assertFalse(self.window._ring_phone.isEnabled())
        self.assertFalse(self.window._phone_test_button.isEnabled())
        self.window._phone.setCurrentIndex(1)
        self.assertEqual(self.changes[-1].phone, PhoneSettings(False, "phone-1"))
        self.window._ring_phone.click()
        self.assertEqual(self.changes[-1].phone, PhoneSettings(True, "phone-1"))
        self.assertTrue(self.window._phone_test_button.isEnabled())
        self.window._phone.setCurrentIndex(0)
        self.assertEqual(self.changes[-1].phone, PhoneSettings(False, None))
        self.assertFalse(self.window._ring_phone.isChecked())

    def test_phones_that_cannot_ring_now_stay_chosen(self):
        config = replace(CONFIG, phone=PhoneSettings(True, "phone-1"))
        cases = {
            "Example phone": {"phone-1": ("Example phone", True)},
            "Example phone (not reachable)": {"phone-1": ("Example phone", False)},
            "phone-1 (not paired)": {},
        }
        for text, phones in cases.items():
            self.kdeconnect.phones = phones
            self.open_with(config)
            with self.subTest(text=text):
                self.assertEqual(self.phones(), ["No phone", text])
                self.assertEqual(self.window._phone.currentText(), text)
                self.window._apply()
                self.assertEqual(self.changes, [])

    def test_missing_kde_connect_is_explained(self):
        self.kdeconnect.running = False
        self.open_with(replace(CONFIG, phone=PhoneSettings(True, "phone-1")))
        self.assertEqual(self.phones(), ["No phone", "phone-1"])
        self.assertIn("does not answer", self.window._phone_note.text())
        self.assertEqual(self.changes, [])

    def test_unpaired_phone_is_explained(self):
        self.assertFalse(self.window._phone_note.isVisible())
        self.kdeconnect.phones = {}
        self.open_with(CONFIG)
        self.assertIn("Pair your phone", self.window._phone_note.text())

    def test_long_result_of_the_phone_test_is_not_cut_off(self):
        self.open_with(replace(CONFIG, phone=PhoneSettings(True, "phone-1")))
        for problem in (None, "A problem that needs a long note. " * 5, None):
            self.window.show_phone_result(problem)
            qt_app.processEvents()
            note = self.window._phone_note
            with self.subTest(problem=problem):
                needed = note.heightForWidth(note.width())
                self.assertGreaterEqual(note.height(), needed)

    def test_phone_test_shows_its_result(self):
        self.open_with(replace(CONFIG, phone=PhoneSettings(False, "phone-1")))
        requests = []
        self.window.phone_test_requested.connect(lambda: requests.append("test"))
        self.window._phone_test_button.click()
        self.assertEqual(requests, ["test"])
        self.window.show_phone_result(None)
        self.assertIn("should ring now", self.window._phone_note.text())
        self.window.show_phone_result("Not reachable.")
        self.assertEqual(self.window._phone_note.text(), "Not reachable.")


if __name__ == "__main__":
    unittest.main()
