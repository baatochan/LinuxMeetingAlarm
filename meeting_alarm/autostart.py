# SPDX-License-Identifier: MIT
"""Starts the app at login, as a systemd user service."""

import os
import subprocess
import sys
from contextlib import suppress
from pathlib import Path

SERVICE = "linux-meeting-alarm.service"
# The exit code if trying again would not help, for example without a config file.
CANNOT_START = 2

SERVICE_TEXT = """\
[Unit]
Description=Meeting Alarm
PartOf=graphical-session.target
After=graphical-session.target
# Gives up after 5 crashes in 10 minutes.
StartLimitIntervalSec=600
StartLimitBurst=5

[Service]
ExecStart="{python}" -m meeting_alarm run
# The minus lets the notification below work even if the folder is gone.
WorkingDirectory=-{folder}
Restart=on-failure
RestartSec=5
RestartPreventExitStatus={cannot_start}
# Edge can be started by the Join button. It must not be closed with the app, and the
# app must not be stopped if Edge runs out of memory.
KillMode=process
OOMPolicy=continue
ExecStopPost=-/bin/sh -c 'test "$$SERVICE_RESULT" = success || \
notify-send --urgency=critical --app-name="Meeting Alarm" \
"Meeting Alarm has stopped because of an error" \
"If its bell is missing in the tray, no meeting will ring. \
Details: journalctl --user -u {service}"'

[Install]
WantedBy=graphical-session.target
"""


class AutostartError(Exception):
    """Starting at login could not be turned on or off."""


def turn_on() -> None:
    """Start the app now and at every login."""
    path = _service_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(service_text(), encoding="utf-8")
    except OSError as exc:
        raise AutostartError(f"Cannot write {path}: {exc}") from exc
    _systemctl("daemon-reload")
    _systemctl("enable", SERVICE)
    # After too many crashes, systemd would refuse to start it for a while. This fails
    # if the service has never run, which does not matter.
    with suppress(AutostartError):
        _systemctl("reset-failed", SERVICE)
    _systemctl("start", SERVICE)


def turn_off() -> None:
    """Stop the service and do not start it at login any more."""
    path = _service_path()
    if not path.exists():
        return
    _systemctl("disable", "--now", SERVICE)
    try:
        path.unlink()
    except OSError as exc:
        raise AutostartError(f"Cannot remove {path}: {exc}") from exc
    _systemctl("daemon-reload")


def service_text() -> str:
    """Return the service file for this copy of the app."""
    # systemd would replace a single % in a path by something else.
    return SERVICE_TEXT.format(
        python=sys.executable.replace("%", "%%"),
        folder=str(Path(__file__).resolve().parents[1]).replace("%", "%%"),
        cannot_start=CANNOT_START,
        service=SERVICE,
    )


def _service_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "systemd" / "user" / SERVICE


def _systemctl(*arguments: str) -> None:
    try:
        subprocess.run(
            ["systemctl", "--user", *arguments],
            capture_output=True,
            check=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        raise AutostartError(f"systemctl failed: {exc.stderr.strip()}") from exc
    except OSError as exc:
        raise AutostartError(f"Cannot run systemctl: {exc}") from exc
