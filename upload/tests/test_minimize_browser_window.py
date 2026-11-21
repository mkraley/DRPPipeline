"""Tests for keeping the DataLumos Chromium window minimized."""

from __future__ import annotations

import sys
import unittest
from unittest.mock import MagicMock, patch

from upload.DataLumosBrowserSession import DataLumosBrowserSession
from upload.minimize_browser_window import (
    _minimize_later,
    _playwright_window_pids,
    keep_browser_window_minimized,
    minimize_again_soon,
    minimize_browser_window,
)
from utils.Args import Args
from utils.Logger import Logger


class TestMinimizeBrowserWindow(unittest.TestCase):
    """CDP minimize calls and the session hook."""

    def setUp(self) -> None:
        """Initialize Args so the session can read upload settings."""
        self._original_argv = sys.argv.copy()
        sys.argv = ["test", "verify_upload"]
        Args.initialize()
        Logger.initialize(log_level="ERROR", log_file=False)

    def tearDown(self) -> None:
        """Restore argv."""
        sys.argv = self._original_argv

    def test_minimize_sets_window_state(self) -> None:
        """The window bounds call asks Chromium to minimize."""
        page = MagicMock()
        session = page.context.new_cdp_session.return_value
        session.send.return_value = {"windowId": 7}

        minimize_browser_window(page)

        session.send.assert_any_call(
            "Browser.setWindowBounds",
            {"windowId": 7, "bounds": {"windowState": "minimized"}},
        )
        session.detach.assert_called_once()

    def test_minimize_again_soon_repeats_after_the_first_call(self) -> None:
        """A late window restore is minimized again without blocking the caller."""
        page = MagicMock()
        page.context.browser.process.pid = 4242
        with patch("upload.minimize_browser_window.minimize_browser_window") as minimize:
            with patch("upload.minimize_browser_window.threading.Thread") as thread:
                minimize_again_soon(page)
        minimize.assert_called_once_with(page)
        self.assertEqual(thread.call_args.kwargs["args"], (4242,))
        self.assertTrue(thread.call_args.kwargs["daemon"])
        thread.return_value.start.assert_called_once()

    def test_later_minimize_does_not_use_the_page(self) -> None:
        """The follow-up thread only has a process id, not the Playwright page."""
        with patch("upload.minimize_browser_window.time.sleep"):
            with patch(
                "upload.minimize_browser_window._minimize_process_windows"
            ) as windows:
                _minimize_later(4242)
        self.assertEqual(windows.call_count, 2)
        windows.assert_called_with(4242)

    def test_window_pids_include_sibling_chrome(self) -> None:
        """The visible window can be a Chrome process beside browser.process."""
        processes = [
            (10, 1, "python.exe"),
            (20, 10, "node.exe"),
            (30, 20, "chrome.exe"),
            (40, 20, "chrome.exe"),
        ]
        pids = _playwright_window_pids(30, processes)
        self.assertIn(40, pids)
        self.assertIn(20, pids)
        self.assertNotIn(10, pids)

    def test_windows_minimize_skips_cdp(self) -> None:
        """A Win32 minimize replaces the Chromium window-bounds call."""
        page = MagicMock()
        page.context.browser.process.pid = 4242
        with patch("upload.minimize_browser_window.sys.platform", "win32"):
            with patch(
                "upload.minimize_browser_window._minimize_process_windows",
                return_value=True,
            ) as win32:
                with patch("upload.minimize_browser_window._minimize_via_cdp") as cdp:
                    minimize_browser_window(page)
        win32.assert_called_once_with(4242)
        cdp.assert_not_called()

    def test_windows_minimize_falls_back_to_cdp(self) -> None:
        """CDP still runs when the Playwright window is not on screen yet."""
        page = MagicMock()
        page.context.browser.process.pid = 4242
        with patch("upload.minimize_browser_window.sys.platform", "win32"):
            with patch(
                "upload.minimize_browser_window._minimize_process_windows",
                return_value=False,
            ):
                with patch("upload.minimize_browser_window.time.sleep"):
                    with patch("upload.minimize_browser_window._minimize_via_cdp") as cdp:
                        minimize_browser_window(page)
        cdp.assert_called_once_with(page)

    def test_minimize_ignores_cdp_errors(self) -> None:
        """A CDP failure does not escape to the caller."""
        page = MagicMock()
        page.context.new_cdp_session.side_effect = RuntimeError("no window")

        minimize_browser_window(page)

    def test_navigation_minimizes_only_the_main_frame(self) -> None:
        """A child frame navigation does not ask to minimize again."""
        page = MagicMock()
        page.main_frame = MagicMock(name="main")
        child = MagicMock(name="child")
        with patch("upload.minimize_browser_window.minimize_browser_window") as mock_min:
            keep_browser_window_minimized(page)
            handlers = {call.args[0]: call.args[1] for call in page.on.call_args_list}
            self.assertEqual(mock_min.call_count, 1)
            handlers["framenavigated"](child)
            self.assertEqual(mock_min.call_count, 1)
            handlers["framenavigated"](page.main_frame)
            self.assertEqual(mock_min.call_count, 2)
            handlers["load"]()
            self.assertEqual(mock_min.call_count, 3)

    def test_headed_session_keeps_the_window_minimized(self) -> None:
        """A visible DataLumos session minimizes after the page is created."""
        Args._config["upload_headless"] = False
        session = DataLumosBrowserSession()
        page = MagicMock()
        browser = MagicMock()
        context = MagicMock()
        context.new_page.return_value = page
        browser.new_context.return_value = context
        playwright = MagicMock()
        playwright.chromium.launch.return_value = browser

        with patch("upload.DataLumosBrowserSession.sync_playwright") as mock_pw:
            mock_pw.return_value.start.return_value = playwright
            with patch(
                "upload.DataLumosBrowserSession.keep_browser_window_minimized"
            ) as mock_keep:
                opened = session.ensure_browser()

        self.assertIs(opened, page)
        mock_keep.assert_called_once_with(page)
        launch_args = playwright.chromium.launch.call_args.kwargs["args"]
        self.assertIn("--start-minimized", launch_args)
        self.assertIn("--disable-backgrounding-occluded-windows", launch_args)

    def test_headless_session_does_not_minimize(self) -> None:
        """Headless launch skips the minimize hook."""
        Args._config["upload_headless"] = True
        session = DataLumosBrowserSession()
        browser = MagicMock()
        context = MagicMock()
        context.new_page.return_value = MagicMock()
        browser.new_context.return_value = context
        playwright = MagicMock()
        playwright.chromium.launch.return_value = browser

        with patch("upload.DataLumosBrowserSession.sync_playwright") as mock_pw:
            mock_pw.return_value.start.return_value = playwright
            with patch(
                "upload.DataLumosBrowserSession.keep_browser_window_minimized"
            ) as mock_keep:
                session.ensure_browser()

        mock_keep.assert_not_called()
        launch_args = playwright.chromium.launch.call_args.kwargs["args"]
        self.assertNotIn("--disable-backgrounding-occluded-windows", launch_args)


if __name__ == "__main__":
    unittest.main()
