# SPDX-License-Identifier: MIT
"""Finds the connected sound outputs and explains their problems."""

import json
import subprocess
from dataclasses import dataclass
from typing import Any

# Short, because the alarm window cannot react while it waits.
PW_DUMP_TIMEOUT_SECONDS = 0.5


class SoundError(Exception):
    """PipeWire did not do what it was asked to."""


@dataclass(frozen=True)
class Output:
    """A connected PipeWire sound output."""

    id: int
    name: str
    description: str
    muted: bool
    is_default: bool
    # Only true if PipeWire is sure. Headphones can share an output with the laptop
    # speakers, and USB and HDMI outputs do not say what is connected to them.
    is_speaker: bool


def list_outputs() -> list[Output]:
    """Return the connected sound outputs."""
    try:
        result = subprocess.run(
            ["pw-dump"],
            capture_output=True,
            check=True,
            text=True,
            timeout=PW_DUMP_TIMEOUT_SECONDS,
        )
        return parse_outputs(result.stdout)
    except Exception as exc:
        # Broad on purpose: whatever is wrong here, the sound itself must still play.
        raise SoundError(f"Cannot list the sound outputs: {exc!r}") from exc


def parse_outputs(pw_dump: str) -> list[Output]:
    """Find the sound outputs in the text printed by `pw-dump`."""
    objects = json.loads(pw_dump)
    default_name = _default_output_name(objects)
    speakers = _find_speakers(objects)
    outputs = []
    for item in objects:
        info = item.get("info") or {}
        properties = info.get("props") or {}
        if properties.get("media.class") != "Audio/Sink":
            continue
        name = properties["node.name"]
        card_and_device = (
            properties.get("device.id"),
            properties.get("card.profile.device"),
        )
        levels = (info.get("params") or {}).get("Props") or []
        outputs.append(
            Output(
                id=item["id"],
                name=name,
                description=properties.get("node.description") or name,
                muted=any(level.get("mute") for level in levels),
                is_default=name == default_name,
                is_speaker=card_and_device in speakers,
            )
        )
    return outputs


def _default_output_name(objects: list[dict[str, Any]]) -> str | None:
    for item in objects:
        for entry in item.get("metadata") or []:
            if entry["key"] == "default.audio.sink":
                return str(entry["value"]["name"])
    return None


def _find_speakers(objects: list[dict[str, Any]]) -> set[tuple[int, int]]:
    """Return the sound card and its device number for each active speaker."""
    return {
        (item["id"], route["device"])
        for item in objects
        for route in ((item.get("info") or {}).get("params") or {}).get("Route") or []
        if "speaker" in route.get("info", [])
    }


def find_problem(output_name: str | None, outputs: list[Output]) -> str | None:
    """Explain why the user may not hear the alarm, or return None."""
    default = next((output for output in outputs if output.is_default), None)
    chosen = next((output for output in outputs if output.name == output_name), None)
    if output_name and not chosen:
        problem = "The chosen sound output is not connected, using the system default."
        if default and default.muted:
            problem += f" {default.description} is muted."
        return problem
    used = chosen or default
    if not used:
        return "No sound output is connected."
    if used.muted:
        return f"{used.description} is muted."
    return None
