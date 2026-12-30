# SPDX-License-Identifier: MIT
"""Writes JSON files that stay complete and private."""

import json
import tempfile
from pathlib import Path
from typing import Any


def write_json(path: Path, data: Any) -> None:
    """Replace the file, or raise OSError or ValueError and leave it as it was."""
    # Replacing a link would cut it off from the file that it points to.
    path = path.resolve()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Writing to a temporary file first means a crash can never leave a half-written
    # file. mkstemp also makes it private, which matters for real meeting titles.
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent)
    temp_file = Path(temp_name)
    try:
        with open(descriptor, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.write("\n")
        temp_file.replace(path)
    finally:
        temp_file.unlink(missing_ok=True)
