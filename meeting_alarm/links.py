# SPDX-License-Identifier: MIT
"""Opens meeting links."""

import shutil
import subprocess
from urllib.parse import urlsplit

from PyQt5.QtCore import QProcess, QUrl
from PyQt5.QtGui import QDesktopServices

TEAMS_HOSTS = ("teams.microsoft.com", "teams.cloud.microsoft")
# The link type that the Teams app registers when it is installed from Edge.
TEAMS_APP_SCHEME = "web+msteams"
# Short, because the alarm window cannot react while it waits.
XDG_MIME_TIMEOUT_SECONDS = 2


def open_link(url: str) -> bool:
    """Open a meeting link and return whether that worked."""
    app_link = teams_app_link(url)
    if (
        app_link
        and _is_teams_app_installed()
        and QProcess.startDetached("xdg-open", [app_link])
    ):
        return True
    # Edge comes first because calls are detected by watching Edge.
    edge = shutil.which("microsoft-edge")
    if edge and QProcess.startDetached(edge, [url]):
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


def _is_teams_app_installed() -> bool:
    try:
        result = subprocess.run(
            ["xdg-mime", "query", "default", f"x-scheme-handler/{TEAMS_APP_SCHEME}"],
            capture_output=True,
            text=True,
            timeout=XDG_MIME_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(result.stdout.strip())
