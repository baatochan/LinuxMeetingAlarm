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
        objects = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise PipeWireError(f"Cannot ask PipeWire: {exc!r}") from exc
    if not isinstance(objects, list) or not all(isinstance(o, dict) for o in objects):
        raise PipeWireError("Unexpected answer from pw-dump")
    return objects


def properties_of(item: dict[str, Any]) -> dict[str, Any]:
    """Return the properties of an object, or nothing if it has none."""
    info = item.get("info")
    properties = info.get("props") if isinstance(info, dict) else None
    return properties if isinstance(properties, dict) else {}
