# SPDX-License-Identifier: MIT
"""Local settings, kept in a JSON file outside the repository."""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .browsers import BROWSERS, DEFAULT_BROWSER
from .json_file import write_json

APP_DIR = "linux-meeting-alarm"


class ConfigError(Exception):
    """The config file is missing or invalid."""


@dataclass(frozen=True)
class Stage:
    """One of the alarms that ring before a meeting."""

    enabled: bool
    minutes_before: int


@dataclass(frozen=True)
class LastAlarm:
    """The alarm for a meeting that has started without the user."""

    enabled: bool
    minutes_after: int


@dataclass(frozen=True)
class PhoneSettings:
    """Whether to ring a phone, and which one."""

    enabled: bool
    # As given by KDE Connect, or None if no phone was chosen.
    device_id: str | None


MAX_MINUTES_BEFORE = 90
MAX_MINUTES_AFTER = 60
DEFAULT_STAGES: tuple[Stage, ...] = (Stage(True, 10), Stage(True, 2), Stage(True, 0))
DEFAULT_LAST_ALARM = LastAlarm(True, 2)

# Each one is a file in assets/sounds. The first one is the default.
ALARM_SOUNDS = ("Platinum", "Krypton", "Scandium", "Oxygen", "Helium", "Beep")


@dataclass(frozen=True)
class Config:
    """The user's settings."""

    calendar_client: Path
    stages: tuple[Stage, ...] = DEFAULT_STAGES
    last_alarm: LastAlarm = DEFAULT_LAST_ALARM
    # One of the names in BROWSERS.
    teams_browser: str = DEFAULT_BROWSER
    # A PipeWire node name, or None for the system default.
    sound_output: str | None = None
    alarm_sound: str = ALARM_SOUNDS[0]
    # In percent, or None to leave the volume alone.
    alarm_volume: int | None = 100
    phone: PhoneSettings = PhoneSettings(False, None)

    @property
    def any_alarm_enabled(self) -> bool:
        """Whether any meeting can ring at all."""
        return self.last_alarm.enabled or any(stage.enabled for stage in self.stages)


def config_path() -> Path:
    """Return where the config file is expected."""
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / APP_DIR / "config.json"


def load_config() -> Config:
    """Read and check the config file."""
    path = config_path()
    data = _read_config_file(path)
    try:
        return _parse_config(data)
    except ConfigError as exc:
        raise ConfigError(f"{exc} in {path}") from None


def save_config(config: Config) -> None:
    """Write the settings that can be changed in the settings window."""
    path = config_path()
    # Everything else in the file stays the way the user wrote it.
    data = _read_config_file(path)
    data["stages"] = [asdict(stage) for stage in config.stages]
    data["last_alarm"] = asdict(config.last_alarm)
    data["sound_output"] = config.sound_output
    data["teams_browser"] = config.teams_browser
    data["alarm_sound"] = config.alarm_sound
    data["alarm_volume"] = config.alarm_volume
    data["phone"] = asdict(config.phone)
    try:
        write_json(path, data)
    except (OSError, ValueError) as exc:
        raise ConfigError(f"Cannot write {path}: {exc}") from exc


def _read_config_file(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"{path} does not exist. See Setup in README.md.") from None
    except (OSError, ValueError) as exc:
        raise ConfigError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"Expected a JSON object in {path}")
    return data


def _parse_config(data: dict[str, Any]) -> Config:
    calendar_client = data.get("calendar_client")
    if not isinstance(calendar_client, str) or not calendar_client:
        raise ConfigError('"calendar_client" is not set')

    sound_output = data.get("sound_output")
    if sound_output is not None and not isinstance(sound_output, str):
        raise ConfigError('"sound_output" must be a name or null')

    teams_browser = data.get("teams_browser", DEFAULT_BROWSER)
    # A list would not even be allowed in the check for a known name.
    if not isinstance(teams_browser, str) or teams_browser not in BROWSERS:
        raise ConfigError(f'"teams_browser" must be one of {", ".join(BROWSERS)}')

    alarm_sound = data.get("alarm_sound", ALARM_SOUNDS[0])
    if alarm_sound not in ALARM_SOUNDS:
        raise ConfigError(f'"alarm_sound" must be one of {", ".join(ALARM_SOUNDS)}')

    alarm_volume = data.get("alarm_volume", 100)
    # isinstance would also accept true and false, which count as integers in Python.
    if alarm_volume is not None and (
        type(alarm_volume) is not int or not 1 <= alarm_volume <= 100
    ):
        raise ConfigError('"alarm_volume" must be from 1 to 100, or null')

    stages = DEFAULT_STAGES
    if "stages" in data:
        stages = _parse_stages(data["stages"])

    last_alarm = DEFAULT_LAST_ALARM
    if "last_alarm" in data:
        last_alarm = _parse_last_alarm(data["last_alarm"])

    phone = PhoneSettings(False, None)
    if "phone" in data:
        phone = _parse_phone(data["phone"])

    return Config(
        calendar_client=Path(os.path.expanduser(calendar_client)),
        stages=stages,
        last_alarm=last_alarm,
        sound_output=sound_output,
        teams_browser=teams_browser,
        alarm_sound=alarm_sound,
        alarm_volume=alarm_volume,
        phone=phone,
    )


def _parse_stages(data: Any) -> tuple[Stage, ...]:
    if not isinstance(data, list) or len(data) != len(DEFAULT_STAGES):
        raise ConfigError(f'"stages" must be a list of {len(DEFAULT_STAGES)}')
    return tuple(_parse_stage(item) for item in data)


def _parse_stage(data: Any) -> Stage:
    if not isinstance(data, dict):
        raise ConfigError('Each of the "stages" must be an object')
    enabled = data.get("enabled")
    minutes_before = data.get("minutes_before")
    if not isinstance(enabled, bool):
        raise ConfigError('"enabled" must be true or false for each of the "stages"')
    if type(minutes_before) is not int or minutes_before < 0:
        raise ConfigError('"minutes_before" must be 0 or more for each of the "stages"')
    # Older versions allowed more. That must not keep the app from starting.
    return Stage(enabled, min(minutes_before, MAX_MINUTES_BEFORE))


def _parse_last_alarm(data: Any) -> LastAlarm:
    if not isinstance(data, dict):
        raise ConfigError('"last_alarm" must be an object')
    enabled = data.get("enabled")
    minutes_after = data.get("minutes_after")
    if not isinstance(enabled, bool):
        raise ConfigError('"enabled" must be true or false for "last_alarm"')
    if type(minutes_after) is not int or not 1 <= minutes_after <= MAX_MINUTES_AFTER:
        raise ConfigError(
            f'"minutes_after" must be from 1 to {MAX_MINUTES_AFTER} for "last_alarm"'
        )
    return LastAlarm(enabled, minutes_after)


def _parse_phone(data: Any) -> PhoneSettings:
    if not isinstance(data, dict):
        raise ConfigError('"phone" must be an object')
    enabled = data.get("enabled")
    device_id = data.get("device_id")
    if not isinstance(enabled, bool):
        raise ConfigError('"enabled" must be true or false for "phone"')
    if device_id is not None and (not isinstance(device_id, str) or not device_id):
        raise ConfigError('"device_id" must be an ID or null for "phone"')
    if enabled and device_id is None:
        raise ConfigError('"device_id" is not set for "phone"')
    return PhoneSettings(enabled, device_id)
