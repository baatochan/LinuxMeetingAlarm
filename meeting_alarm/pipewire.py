# SPDX-License-Identifier: MIT
"""Asks PipeWire, the sound system, what is connected and running."""

import json
import subprocess
from typing import Any

# Short, because the alarm window cannot react while it waits.
PW_DUMP_TIMEOUT_SECONDS = 0.5


class PipeWireError(Exception):
    """PipeWire did not do what it was asked to."""


def read_objects() -> list[dict[str, Any]]:
    """Return everything that PipeWire knows, as described by `pw-dump`."""
    try:
        result = subprocess.run(
            ["pw-dump"],
            capture_output=True,
            check=True,
            text=True,
            timeout=PW_DUMP_TIMEOUT_SECONDS,
        )
        return parse_objects(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise PipeWireError(f"Cannot ask PipeWire: {exc!r}") from exc


def parse_objects(pw_dump: str) -> list[dict[str, Any]]:
    """Read the text printed by `pw-dump`.

    If something changes in the meantime, `pw-dump` prints more lists after the first
    one, with the new state of the changed objects.
    """
    decoder = json.JSONDecoder()
    objects: list[dict[str, Any]] = []
    rest = pw_dump.strip()
    while rest:
        update, end = decoder.raw_decode(rest)
        rest = rest[end:].lstrip()
        if not isinstance(update, list) or not all(isinstance(o, dict) for o in update):
            raise ValueError("expected a list of objects")
        changed_ids = {item.get("id") for item in update}
        objects = [item for item in objects if item.get("id") not in changed_ids]
        objects += update
    return objects


def properties_of(item: dict[str, Any]) -> dict[str, Any]:
    """Return the properties of an object, or nothing if it has none."""
    info = item.get("info")
    properties = info.get("props") if isinstance(info, dict) else None
    return properties if isinstance(properties, dict) else {}
