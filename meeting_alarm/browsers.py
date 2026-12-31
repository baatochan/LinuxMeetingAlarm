# SPDX-License-Identifier: MIT
"""The browsers in which Teams can run."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Browser:
    """What the app has to know about a browser."""

    # Any of these can start it. The names differ between packages.
    commands: tuple[str, ...]
    # As PipeWire shows them when the browser uses the microphone.
    process_names: tuple[str, ...]
    # How the desktop files of its installed web apps begin, or None if it has none.
    app_file_prefix: str | None


# By the name that the user sees. The first one is the default.
BROWSERS = {
    "Edge": Browser(
        ("microsoft-edge", "microsoft-edge-stable"), ("msedge",), "msedge-"
    ),
    "Chrome": Browser(
        ("google-chrome", "google-chrome-stable"), ("chrome",), "chrome-"
    ),
    "Chromium": Browser(
        ("chromium", "chromium-browser"), ("chromium", "chrome"), "chrome-"
    ),
    "Firefox": Browser(
        ("firefox", "firefox-esr"), ("firefox", "firefox-esr", "firefox-bin"), None
    ),
}
DEFAULT_BROWSER = next(iter(BROWSERS))
