"""Tests for the USFS source comparer."""

import unittest
from unittest.mock import MagicMock, patch

from check_source.UsfsSourceCheck import UsfsSourceCheck

_DETAIL = """
<html><body><dl>
<dt>Title:</dt><dd>Forest inventory</dd>
<dt>Abstract:</dt><dd>Plot measurements.</dd>
<dt>Keywords:</dt><dd>forest</dd>
<dt>Data Access:</dt>
<dd class="product"><ul>
<li>View <a href="/rds/archive/products/RDS-2026-0018/_metadata_RDS-2026-0018.html">metadata</a></li>
<li><a href="/rds/archive/products/RDS-2026-0018/data.zip">data.zip</a><em>(1 KB;</em></li>
</ul></dd>
</dl></body></html>
"""

_SOURCE = "https://www.fs.usda.gov/rds/archive/catalog/RDS-2026-0018"


class TestUsfsSourceCheck(unittest.TestCase):
    """USFS comparer uses catalog HTML and does not download publication files."""

    def test_title_change_and_matching_file(self) -> None:
        """A new title is a metadata change when the zip is already published."""
        downloads: list[str] = []

        def fetch(url: str) -> tuple[int, str, bool]:
            downloads.append(url)
            if url.endswith(".html"):
                return 200, "<html></html>", False
            return 200, _DETAIL, False

        report = UsfsSourceCheck(fetch_page=fetch, probe=lambda _url: (None, None)).compare(
            {
                "source_url": _SOURCE,
                "title": "Old title",
                "summary": "Plot measurements.",
                "keywords": "forest",
                "download_date": "2026-05-26",
            },
            {"data.zip": 1024},
            [],
        )
        self.assertFalse(report.page_gone)
        self.assertEqual(report.metadata_after["title"], "Forest inventory")
        self.assertEqual(report.added, [])
        self.assertEqual(report.changed, [])
        self.assertTrue(all(not url.endswith("data.zip") for url in downloads))

    def test_probe_date_marks_a_same_size_file_changed(self) -> None:
        """HEAD Last-Modified is used even when the catalog already lists a size."""
        probed: list[str] = []

        def probe(url: str) -> tuple[int | None, str | None]:
            probed.append(url)
            return None, "2026-11-12"

        report = UsfsSourceCheck(
            fetch_page=lambda url: (200, "<html></html>" if url.endswith(".html") else _DETAIL, False),
            probe=probe,
        ).compare(
            {
                "source_url": _SOURCE,
                "title": "Forest inventory",
                "summary": "Plot measurements.",
                "keywords": "forest",
                "download_date": "2026-05-26",
            },
            {"data.zip": 1024},
            [],
        )
        self.assertEqual(report.changed[0].relative_path, "data.zip")
        self.assertTrue(probed)

    def test_maintenance_page_is_not_a_file_deletion(self) -> None:
        """A maintenance notice is a failed check, not an empty file list."""
        html = "<html><body>Database currently under maintenance. Please try again later.</body></html>"
        with self.assertRaises(RuntimeError) as caught:
            UsfsSourceCheck(
                fetch_page=lambda _url: (200, html, False),
                probe=lambda _url: (None, None),
            ).compare(
                {"source_url": _SOURCE, "title": "Forest inventory"},
                {"data.zip": 1024},
                [],
            )
        self.assertIn("maintenance", str(caught.exception).lower())

    def test_missing_catalog_page(self) -> None:
        """HTTP 404 is a gone catalog page."""
        report = UsfsSourceCheck(
            fetch_page=lambda _url: (404, "", False),
            probe=lambda _url: (None, None),
        ).compare({"source_url": _SOURCE}, {}, [])
        self.assertTrue(report.page_gone)
        self.assertIn("404", report.unavailable_reason)

    @patch("check_source.UsfsSourceCheck.UsfsPageDownloader")
    def test_default_fetch_uses_the_collector_fallback(self, downloader_cls: MagicMock) -> None:
        """The default fetch opens the USFS browser and closes it with the check."""
        downloader = downloader_cls.return_value

        def fetch(url: str, _downloader: object, timeout: int = 60) -> tuple[int, str, None, bool]:
            if url.endswith(".html"):
                return 200, "<html></html>", None, False
            return 200, _DETAIL, None, False

        with patch("check_source.UsfsSourceCheck.fetch_usfs_page_body", side_effect=fetch) as fetch_page:
            checker = UsfsSourceCheck(probe=lambda _url: (None, None))
            report = checker.compare(
                {"source_url": _SOURCE, "title": "Forest inventory"},
                {"data.zip": 1024},
                [],
            )
            checker.close()
        self.assertFalse(report.page_gone)
        self.assertGreaterEqual(fetch_page.call_count, 1)
        downloader.close.assert_called_once()
