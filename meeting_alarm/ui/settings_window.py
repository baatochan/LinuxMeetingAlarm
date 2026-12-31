# SPDX-License-Identifier: MIT
"""The settings window. Every change is applied right away."""

from dataclasses import replace

from PyQt5.QtCore import QEvent, QSignalBlocker, Qt, pyqtSignal
from PyQt5.QtGui import QHideEvent, QShowEvent
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..browsers import BROWSERS
from ..config import (
    ALARM_SOUNDS,
    MAX_MINUTES_AFTER,
    MAX_MINUTES_BEFORE,
    Config,
    LastAlarm,
    PhoneSettings,
    Stage,
)
from ..outputs import Output, find_problem, list_outputs
from ..phone import RING_AFTER_SECONDS, PhoneError, list_phones
from ..pipewire import PipeWireError

STAGE_NAMES = ("First alarm", "Second alarm", "Third alarm")
WIDTH = 560


class SettingsWindow(QWidget):
    """Lets the user change the alarm times, the sound and the phone."""

    config_changed = pyqtSignal(Config)
    sound_test_toggled = pyqtSignal()
    phone_test_requested = pyqtSignal()

    def __init__(self, config: Config) -> None:
        super().__init__()
        self._config = config
        self._outputs: list[Output] = []
        self._outputs_error: str | None = None
        self._has_phones = False
        self._phones_error: str | None = None
        self.setWindowTitle("Meeting Alarm settings")
        layout = QVBoxLayout(self)
        layout.addWidget(self._create_times_section())
        layout.addWidget(self._create_sound_section())
        layout.addWidget(self._create_phone_section())
        layout.addStretch()
        self.setFixedWidth(WIDTH)
        self._refresh_devices()

    @property
    def is_testing_sound(self) -> bool:
        """Whether the user wants to hear the alarm sound now."""
        return self._test_button.isChecked()

    def stop_sound_test(self) -> None:
        """End the sound test, for example because a real alarm rings."""
        self._test_button.setChecked(False)

    def show_sound_problem(self, problem: str | None) -> None:
        """Explain why the user may not hear the sound test."""
        _set_note(self._output_note, problem)
        self._fit_height()

    def show_phone_result(self, problem: str | None) -> None:
        """Say whether the phone rings now."""
        _set_note(
            self._phone_note, problem or "Your phone should ring now. Stop it there."
        )
        self._fit_height()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        """Look for devices that were connected in the meantime."""
        self._refresh_devices()
        super().showEvent(event)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        """Look for new devices when the user comes back to the window."""
        if event.type() == QEvent.ActivationChange and self.isActiveWindow():
            self._refresh_devices()
        super().changeEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        """End the sound test, because its button is not reachable any more."""
        self.stop_sound_test()
        super().hideEvent(event)

    def _create_times_section(self) -> QGroupBox:
        section = QGroupBox("Alarm times")
        layout = QVBoxLayout(section)
        self._stage_inputs: list[tuple[QCheckBox, QSpinBox]] = []
        for name, stage in zip(STAGE_NAMES, self._config.stages, strict=True):
            minutes = QSpinBox()
            minutes.setRange(0, MAX_MINUTES_BEFORE)
            minutes.setSuffix(" min before the start")
            minutes.setSpecialValueText("At the start")
            minutes.setValue(stage.minutes_before)
            enabled = self._add_alarm(layout, name, stage.enabled, minutes)
            self._stage_inputs.append((enabled, minutes))

        last_alarm = self._config.last_alarm
        self._last_minutes = QSpinBox()
        self._last_minutes.setRange(1, MAX_MINUTES_AFTER)
        self._last_minutes.setSuffix(" min after the start")
        self._last_minutes.setValue(last_alarm.minutes_after)
        self._last_enabled = self._add_alarm(
            layout, "Last alarm", last_alarm.enabled, self._last_minutes
        )
        self._last_alarm_note = _note()
        self._last_alarm_note.setText(
            "The last alarm only rings if you are not in a call, and only for meetings "
            "with a link that are still running."
        )
        layout.addWidget(self._last_alarm_note)
        self._browser = QComboBox()
        self._browser.addItems(BROWSERS)
        self._browser.setCurrentText(self._config.teams_browser)
        self._browser.currentIndexChanged.connect(self._apply)
        browser_row = QHBoxLayout()
        browser_row.addWidget(QLabel("I use Teams in:"))
        browser_row.addStretch()
        browser_row.addWidget(self._browser)
        layout.addLayout(browser_row)
        self._times_note = _note()
        layout.addWidget(self._times_note)
        return section

    def _add_alarm(
        self, layout: QVBoxLayout, name: str, is_enabled: bool, minutes: QSpinBox
    ) -> QCheckBox:
        enabled = QCheckBox(name)
        enabled.setChecked(is_enabled)
        minutes.setEnabled(is_enabled)
        # Otherwise typing "15" would first apply 1.
        minutes.setKeyboardTracking(False)
        enabled.toggled.connect(minutes.setEnabled)
        enabled.toggled.connect(self._apply)
        minutes.valueChanged.connect(self._apply)

        row = QHBoxLayout()
        row.addWidget(enabled)
        row.addStretch()
        row.addWidget(minutes)
        layout.addLayout(row)
        return enabled

    def _create_sound_section(self) -> QGroupBox:
        self._output = QComboBox()
        # Names of sound outputs can be very long.
        self._output.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLength)
        self._output.setMinimumContentsLength(30)
        self._output.currentIndexChanged.connect(self._apply)
        self._output_note = _note()

        self._sound = QComboBox()
        self._sound.addItems(ALARM_SOUNDS)
        self._sound.setCurrentText(self._config.alarm_sound)
        self._sound.currentIndexChanged.connect(self._apply)

        volume = self._config.alarm_volume
        self._change_volume = QCheckBox("Change it while an alarm rings")
        self._change_volume.setChecked(volume is not None)
        self._change_volume.toggled.connect(self._apply)
        self._volume = QSlider(Qt.Horizontal)
        self._volume.setRange(1, 100)
        self._volume.setValue(100 if volume is None else volume)
        self._volume_text = QLabel()
        self._volume_text.setMinimumWidth(
            self._volume_text.fontMetrics().horizontalAdvance("100%")
        )
        self._show_volume(self._volume.value())
        # Applied only when the slider is released, but its number follows at once.
        self._volume.setTracking(False)
        self._volume.sliderMoved.connect(self._show_volume)
        self._volume.valueChanged.connect(self._show_volume)
        self._volume.valueChanged.connect(self._apply)
        volume_row = QHBoxLayout()
        volume_row.addWidget(self._volume)
        volume_row.addWidget(self._volume_text)

        self._test_button = QPushButton("Test the sound")
        self._test_button.setCheckable(True)
        self._test_button.toggled.connect(self._show_test_state)
        self._test_button.toggled.connect(self.sound_test_toggled)

        section = QGroupBox("Sound")
        layout = QFormLayout(section)
        layout.addRow("Play on:", self._output)
        layout.addRow("", self._output_note)
        layout.addRow("Alarm sound:", self._sound)
        layout.addRow("Volume:", self._change_volume)
        layout.addRow("", volume_row)
        layout.addRow("", self._test_button)
        return section

    def _create_phone_section(self) -> QGroupBox:
        self._ring_phone = QCheckBox(
            f"Ring it if I do not react for {RING_AFTER_SECONDS} seconds"
        )
        self._ring_phone.setChecked(self._config.phone.enabled)
        self._ring_phone.toggled.connect(self._apply)
        self._phone = QComboBox()
        self._phone.currentIndexChanged.connect(self._apply)
        self._phone_note = _note()
        self._phone_test_button = QPushButton("Ring the phone now")
        self._phone_test_button.clicked.connect(self.phone_test_requested)

        section = QGroupBox("Phone")
        layout = QFormLayout(section)
        layout.addRow("Phone:", self._phone)
        layout.addRow(self._ring_phone)
        layout.addRow("", self._phone_note)
        layout.addRow("", self._phone_test_button)
        return section

    def _refresh_devices(self) -> None:
        self._refresh_outputs()
        self._refresh_phones()
        self._update_notes()

    def _refresh_phones(self) -> None:
        try:
            phones = list_phones()
            self._phones_error = None
        except PhoneError as exc:
            phones = []
            self._phones_error = str(exc)
        items: list[tuple[str, str | None]] = [("No phone", None)]
        items += [
            (
                phone.name if phone.reachable else f"{phone.name} (not reachable)",
                phone.id,
            )
            for phone in phones
        ]
        chosen = self._config.phone.device_id
        if chosen not in [id_ for _, id_ in items]:
            note = "" if self._phones_error else " (not paired)"
            items.append((f"{chosen}{note}", chosen))
        self._has_phones = bool(phones)
        _fill(self._phone, items, chosen)

    def _refresh_outputs(self) -> None:
        try:
            self._outputs = list_outputs()
            self._outputs_error = None
        except PipeWireError as exc:
            self._outputs = []
            self._outputs_error = str(exc)
        items: list[tuple[str, str | None]] = [("System default", None)]
        items += [(output.description, output.name) for output in self._outputs]
        chosen = self._config.sound_output
        if chosen not in [name for _, name in items]:
            note = "" if self._outputs_error else " (not connected)"
            items.append((f"{chosen}{note}", chosen))

        _fill(self._output, items, chosen)

    def _apply(self) -> None:
        device_id = self._phone.currentData()
        config = replace(
            self._config,
            stages=tuple(
                Stage(enabled.isChecked(), minutes.value())
                for enabled, minutes in self._stage_inputs
            ),
            last_alarm=LastAlarm(
                self._last_enabled.isChecked(), self._last_minutes.value()
            ),
            sound_output=self._output.currentData(),
            teams_browser=self._browser.currentText(),
            alarm_sound=self._sound.currentText(),
            alarm_volume=(
                self._volume.value() if self._change_volume.isChecked() else None
            ),
            phone=PhoneSettings(
                self._ring_phone.isChecked() and device_id is not None, device_id
            ),
        )
        if config != self._config:
            self._config = config
            self._update_notes()
            self.config_changed.emit(config)

    def _update_notes(self) -> None:
        _set_note(
            self._times_note,
            None
            if self._config.any_alarm_enabled
            else "All alarms are off, so no meeting will ring.",
        )
        _set_note(
            self._output_note,
            self._outputs_error
            or find_problem(self._config.sound_output, self._outputs),
        )
        self._volume.setEnabled(self._config.alarm_volume is not None)

        has_phone = self._config.phone.device_id is not None
        self._ring_phone.setEnabled(has_phone)
        if not has_phone:
            self._ring_phone.setChecked(False)
        self._phone_test_button.setEnabled(has_phone)
        pairing_hint = None if self._has_phones else "Pair your phone in KDE Connect."
        _set_note(self._phone_note, self._phones_error or pairing_hint)
        self._fit_height()

    def _fit_height(self) -> None:
        # Qt does not make room by itself for a note that appears or gets longer. The
        # height only depends on the width while a note is visible.
        layout = self.layout()
        for section in self.findChildren(QGroupBox):
            # Otherwise a note that has just disappeared would still be counted.
            section.layout().activate()
        if layout.hasHeightForWidth():
            self.setFixedHeight(layout.totalHeightForWidth(WIDTH))
        else:
            self.setFixedHeight(layout.totalSizeHint().height())

    def _show_volume(self, percent: int) -> None:
        self._volume_text.setText(f"{percent}%")

    def _show_test_state(self, testing: bool) -> None:
        self._test_button.setText("Stop the sound" if testing else "Test the sound")
        if not testing:
            self._update_notes()


def _fill(
    combo_box: QComboBox, items: list[tuple[str, str | None]], chosen: str | None
) -> None:
    # Filling the list is not a choice made by the user.
    blocker = QSignalBlocker(combo_box)
    combo_box.clear()
    for text, value in items:
        combo_box.addItem(text, value)
    combo_box.setCurrentIndex(combo_box.findData(chosen))
    blocker.unblock()


def _note() -> QLabel:
    note = QLabel()
    note.setTextFormat(Qt.PlainText)
    note.setWordWrap(True)
    # KDE gives a field the whole width only if it asks for it. Otherwise even short
    # notes would be wrapped.
    policy = note.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Expanding)
    note.setSizePolicy(policy)
    return note


def _set_note(note: QLabel, text: str | None) -> None:
    note.setText(text or "")
    note.setVisible(text is not None)
