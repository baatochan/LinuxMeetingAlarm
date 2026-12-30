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
    outputs = []
    for item in objects:
        info = item.get("info") or {}
        properties = info.get("props") or {}
        if properties.get("media.class") != "Audio/Sink":
            continue
        name = properties["node.name"]
        levels = (info.get("params") or {}).get("Props") or []
        outputs.append(
            Output(
                id=item["id"],
                name=name,
                description=properties.get("node.description") or name,
                muted=any(level.get("mute") for level in levels),
                is_default=name == default_name,
            )
        )
    return outputs


def _default_output_name(objects: list[dict[str, Any]]) -> str | None:
    for item in objects:
        for entry in item.get("metadata") or []:
            if entry["key"] == "default.audio.sink":
                return str(entry["value"]["name"])
    return None


def check_output(output_name: str | None) -> str | None:
    """Ask PipeWire whether the user would hear the alarm, and explain why not."""
    try:
        return find_problem(output_name, list_outputs())
    except SoundError as exc:
        return str(exc)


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
