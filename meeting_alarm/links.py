# SPDX-License-Identifier: MIT
"""Opens meeting links."""

import shutil
import subprocess
from urllib.parse import urlsplit

from PyQt5.QtCore import QProcess, QUrl
from PyQt5.QtGui import QDesktopServices

from .browsers import Browser

TEAMS_HOSTS = ("teams.microsoft.com", "teams.cloud.microsoft")
# The link type that the Teams app registers when it is installed from a browser.
TEAMS_APP_SCHEME = "web+msteams"
# Short, because the alarm window cannot react while it waits.
XDG_MIME_TIMEOUT_SECONDS = 2


def open_link(url: str, browser: Browser) -> bool:
    """Open a meeting link in this browser, and return whether that worked."""
    app_link = teams_app_link(url)
    if (
        app_link
        and _has_teams_app(browser)
        and QProcess.startDetached("xdg-open", [app_link])
    ):
        return True
    for command in browser.commands:
        path = shutil.which(command)
        if path and QProcess.startDetached(path, [url]):
            return True
    return QDesktopServices.openUrl(QUrl(url))


def teams_app_link(url: str) -> str | None:
    """Return the link that opens a meeting in the Teams app, or None if it cannot."""
    parts = urlsplit(url)
    if parts.hostname not in TEAMS_HOSTS or not parts.path.startswith(
        "/l/meetup-join/"
    ):
        return None
    query = f"?{parts.query}" if parts.query else ""
    return f"{TEAMS_APP_SCHEME}:{parts.path}{query}"


def _has_teams_app(browser: Browser) -> bool:
    if browser.app_file_prefix is None:
        return False
    try:
        result = subprocess.run(
            ["xdg-mime", "query", "default", f"x-scheme-handler/{TEAMS_APP_SCHEME}"],
            capture_output=True,
            text=True,
            timeout=XDG_MIME_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    # The app can also belong to another browser, where calls would not be noticed.
    return result.stdout.startswith(browser.app_file_prefix)
