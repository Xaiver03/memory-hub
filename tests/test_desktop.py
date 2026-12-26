import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memoryhub import core, desktop


class DesktopTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name).resolve() / "data"
        with core.locked(self.home, init=True):
            core.init(self.home)
        self.session = desktop.Session(self.home)
        self.addCleanup(self.session.close)

    @patch("memoryhub.desktop.webbrowser.open", return_value=True)
    def test_tray_starts_on_demand_and_revokes_session(self, browser):
        self.assertIsNone(self.session.server)
        self.session.open()
        first = self.session.server
        self.assertEqual(first.server_address[0], "127.0.0.1")
        self.session.open()
        self.assertIs(first, self.session.server)
        self.session.close()
        self.assertEqual(first.fileno(), -1)
        self.session.open()
        self.assertNotEqual(first.token, self.session.server.token)
        self.assertEqual(browser.call_count, 3)

    @patch("memoryhub.desktop.webbrowser.open", return_value=True)
    def test_dashboard_without_listener(self, browser):
        self.session.dashboard()
        self.assertIsNone(self.session.server)
        target = self.home / "status.html"
        self.assertTrue(target.is_file())
        browser.assert_called_once_with(target.as_uri())

    @patch("memoryhub.desktop.webbrowser.open", return_value=False)
    def test_browser_failure_stops_server(self, browser):
        with self.assertRaises(core.Problem):
            self.session.open()
        self.assertIsNone(self.session.server)
        self.assertFalse(self.session.thread.is_alive())
