"""Tests for the USFS source comparer."""

import unittest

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

    def test_missing_catalog_page(self) -> None:
        """HTTP 404 is a gone catalog page."""
        report = UsfsSourceCheck(
            fetch_page=lambda _url: (404, "", False),
            probe=lambda _url: (None, None),
        ).compare({"source_url": _SOURCE}, {}, [])
        self.assertTrue(report.page_gone)
        self.assertIn("404", report.unavailable_reason)
