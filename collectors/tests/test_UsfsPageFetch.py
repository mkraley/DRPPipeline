"""Tests for the USFS HTTP-then-browser page fetch."""

import unittest
from unittest.mock import MagicMock, patch

from collectors.UsfsPageFetch import fetch_usfs_page_body


class TestUsfsPageFetch(unittest.TestCase):
    """A successful HTTP body skips the browser; a failure uses it."""

    @patch("collectors.UsfsPageFetch.fetch_page_body", return_value=(200, "<html></html>", "text/html", False))
    def test_http_success_does_not_open_the_browser(self, _fetch: MagicMock) -> None:
        """A 200 body is returned as-is."""
        downloader = MagicMock()
        result = fetch_usfs_page_body("https://www.fs.usda.gov/rds/archive/catalog/RDS-1", downloader)
        self.assertEqual(result, (200, "<html></html>", "text/html", False))
        downloader.fetch_page_html.assert_not_called()

    @patch("collectors.UsfsPageFetch.fetch_page_body", return_value=(0, "", None, False))
    def test_http_failure_uses_playwright(self, _fetch: MagicMock) -> None:
        """A certificate or connection failure loads the page in the browser."""
        downloader = MagicMock()
        downloader.fetch_page_html.return_value = (200, "<html>browser</html>", "text/html", False)
        result = fetch_usfs_page_body("https://www.fs.usda.gov/rds/archive/catalog/RDS-1", downloader)
        self.assertEqual(result[1], "<html>browser</html>")
        downloader.fetch_page_html.assert_called_once_with(
            "https://www.fs.usda.gov/rds/archive/catalog/RDS-1",
            timeout=60,
        )
