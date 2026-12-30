# SPDX-License-Identifier: MIT
import subprocess
import unittest
from unittest.mock import patch

from meeting_alarm.links import open_link, teams_app_link

MEETING = "https://teams.microsoft.com/l/meetup-join/19%3aexample/0?context=%7b%7d"
APP_LINK = "web+msteams:/l/meetup-join/19%3aexample/0?context=%7b%7d"
EDGE = "/usr/bin/microsoft-edge"


class TeamsAppLinkTest(unittest.TestCase):
    def test_teams_meetings_can_be_opened_in_the_app(self):
        self.assertEqual(teams_app_link(MEETING), APP_LINK)

    def test_other_links_cannot(self):
        for url in (
            "https://example.com/l/meetup-join/1",
            "https://teams.microsoft.com.example.com/l/meetup-join/1",
            "https://teams.microsoft.com/meet/123?p=example",
        ):
            with self.subTest(url=url):
                self.assertIsNone(teams_app_link(url))


class OpenLinkTest(unittest.TestCase):
    def setUp(self):
        self.which = self.patch("shutil.which", return_value=EDGE)
        self.start = self.patch("QProcess.startDetached", return_value=True)
        self.default_browser = self.patch("QDesktopServices.openUrl", return_value=True)
        self.run = self.patch("subprocess.run")
        self.run.return_value.stdout = "teams-app.desktop\n"

    def patch(self, name, **options):
        patcher = patch(f"meeting_alarm.links.{name}", **options)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_prefers_the_teams_app(self):
        self.assertTrue(open_link(MEETING))
        self.start.assert_called_once_with("xdg-open", [APP_LINK])

    def test_uses_edge_without_the_teams_app(self):
        self.run.return_value.stdout = ""
        self.assertTrue(open_link(MEETING))
        self.start.assert_called_once_with(EDGE, [MEETING])

    def test_uses_edge_if_the_app_cannot_be_looked_up_or_started(self):
        for error in (OSError("missing"), subprocess.TimeoutExpired("xdg-mime", 2)):
            self.run.side_effect = error
            self.start.reset_mock()
            with self.subTest(error=error):
                self.assertTrue(open_link(MEETING))
                self.start.assert_called_once_with(EDGE, [MEETING])
        self.run.side_effect = None
        self.start.side_effect = [False, True]
        self.assertTrue(open_link(MEETING))
        self.start.assert_called_with(EDGE, [MEETING])

    def test_uses_edge_for_other_links(self):
        self.assertTrue(open_link("https://example.com"))
        self.start.assert_called_once_with(EDGE, ["https://example.com"])
        self.default_browser.assert_not_called()

    def test_uses_the_default_browser_without_edge(self):
        self.which.return_value = None
        self.assertTrue(open_link("https://example.com"))
        self.default_browser.assert_called_once()

    def test_reports_a_failure(self):
        self.start.return_value = False
        self.default_browser.return_value = False
        self.assertFalse(open_link(MEETING))


if __name__ == "__main__":
    unittest.main()
