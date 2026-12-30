# SPDX-License-Identifier: MIT
"""Stands in for PipeWire, so the tests never play sound or change the volume."""

import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch


def sink(id_, name, muted=False, card=None, device=None):
    """Return a sound output as `pw-dump` describes it."""
    return {
        "id": id_,
        "info": {
            "props": {
                "media.class": "Audio/Sink",
                "node.name": name,
                "node.description": f"The {name}",
                "device.id": card,
                "card.profile.device": device,
            },
            "params": {"Props": [{"mute": muted}, {"params": []}]},
        },
    }


def sound_card(id_, device, port):
    """Return a sound card with one active port, like "speaker" or "headphones"."""
    route = {"direction": "Output", "device": device, "info": [2, "port.type", port]}
    return {"id": id_, "info": {"params": {"Route": [route]}}}


def default_output(name):
    """Return the metadata entry that names the default output."""
    return {"key": "default.audio.sink", "value": {"name": name}}


class FakePipeWire:
    """Replaces the PipeWire commands with scripts for the duration of a test."""

    def __init__(self, test):
        temp_dir = tempfile.TemporaryDirectory()
        test.addCleanup(temp_dir.cleanup)
        self.commands = Path(temp_dir.name)
        self._plays = self.commands / "plays"
        self._volume = self.commands / "volume"
        environment = patch.dict(os.environ, {"PATH": f"{self.commands}:/usr/bin:/bin"})
        environment.start()
        test.addCleanup(environment.stop)

        self.connect("speaker")
        self.volume = 70
        self.set_player("exec sleep 10")
        self.add_command(
            "wpctl",
            f"""
            [ "$2" = 4 ] || exit 1
            case $1 in
                get-volume)
                    percent=$(cat {self._volume})
                    printf "Volume: %d.%02d" $((percent / 100)) $((percent % 100)) ;;
                set-volume) echo "${{3%\\%}}" > {self._volume} ;;
            esac""",
        )

    def add_command(self, name, script):
        """Create or replace a command."""
        path = self.commands / name
        path.write_text(f"#!/bin/sh\n{script}\n")
        path.chmod(0o755)

    def connect(self, *ports):
        """Connect one output called "speakers" that plays through the given port."""
        outputs = [sink(4, "speakers", card=9, device=3)] if ports else []
        cards = [sound_card(9, device=3, port=port) for port in ports]
        self.add_command("pw-dump", f"echo '{json.dumps(outputs + cards)}'")

    def set_player(self, script):
        """Choose what `pw-play` does after its start was noted."""
        self.add_command("pw-play", f'echo "$@" >> {self._plays}\n{script}')

    def plays(self):
        """Return the arguments of every `pw-play` call."""
        return self._plays.read_text().splitlines() if self._plays.exists() else []

    @property
    def volume(self):
        """The volume of the output, in percent."""
        return int(self._volume.read_text())

    @volume.setter
    def volume(self, percent):
        self._volume.write_text(str(percent))
