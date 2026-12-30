# SPDX-License-Identifier: MIT
"""Local settings, kept in a JSON file outside the repository."""

import json
import os
from dataclasses import dataclass
from pathlib import Path

APP_DIR = "linux-meeting-alarm"


class ConfigError(Exception):
    """The config file is missing or invalid."""


@dataclass(frozen=True)
class Config:
    """The user's settings."""

    calendar_client: Path


def config_path() -> Path:
    """Return where the config file is expected."""
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / APP_DIR / "config.json"


def load_config() -> Config:
    """Read and check the config file."""
    path = config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"{path} does not exist. See Setup in README.md.") from None
    except (OSError, ValueError) as exc:
        raise ConfigError(f"Cannot read {path}: {exc}") from exc

    calendar_client = data.get("calendar_client") if isinstance(data, dict) else None
    if not isinstance(calendar_client, str) or not calendar_client:
        raise ConfigError(f'"calendar_client" is not set in {path}')
    return Config(calendar_client=Path(os.path.expanduser(calendar_client)))
