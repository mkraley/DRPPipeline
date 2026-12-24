"""Tests for the Data.gov source comparer."""

import json
import unittest
from typing import Any

from check_source.DataGovSourceCheck import DataGovSourceCheck
from collectors.ContentLengthProbe import ContentLengthProbe
from utils.Logger import Logger

_SOURCE = "https://catalog.data.gov/dataset/air-quality"
_CSV = "https://www.epa.gov/data/air.csv"
_DOCX = "https://www.epa.gov/data/Description%20of%20Air.docx"
_APP = "https://enviro.epa.gov/enviro/em4ef.home"


def _catalog(distributions: list[dict[str, str]], title: str = "Air Quality") -> str:
    """Return a minimal catalog page with JSON-LD distributions."""
    dataset = {"@type": "Dataset", "name": title, "distribution": distributions}
    return (
        "<html><body><script type=\"application/ld+json\">"
        f"{json.dumps(dataset)}</script><h1>{title}</h1></body></html>"
    )


class _Browser:
    """Fake source: one catalog page and fixed probe answers."""

    def __init__(self, html: str, probes: dict[str, ContentLengthProbe], status: int = 200) -> None:
        self.html = html
        self.status = status
        self.probes = probes
        self.closed = False

    def fetch(self, url: str) -> tuple[int, str]:
        """Return the canned catalog page."""
        return self.status, self.html

    def probe_download(self, url: str) -> ContentLengthProbe:
        """Return the canned probe for ``url``."""
        return self.probes.get(url, ContentLengthProbe())

    def close(self) -> None:
        """Record that the check closed the probe session."""
        self.closed = True


def _check(browser: _Browser) -> DataGovSourceCheck:
    """Build a comparer that uses ``browser`` for the page and the probes."""
    return DataGovSourceCheck(agency="EPA", office="OA", fetch_page=browser.fetch, prober=browser)


def _record(**values: Any) -> dict[str, Any]:
    """Return a projects row for the sample catalog."""
    row = {"source_url": _SOURCE, "title": "Air Quality", "download_date": "2026-05-26"}
    row.update(values)
    return row


class TestDataGovSourceCheck(unittest.TestCase):
    """The comparer reads the catalog page and HEADs files; nothing is downloaded."""

    def setUp(self) -> None:
        """The comparer logs skipped files, so the logger must be ready."""
        Logger.initialize(log_level="ERROR", log_file=False)

    def test_unpublished_file_is_added_with_the_collector_name(self) -> None:
        """A catalog file missing from DataLumos is added under the URL's file name."""
        browser = _Browser(
            _catalog([
                {"contentUrl": _CSV, "encodingFormat": "text/csv"},
                {"contentUrl": _DOCX, "encodingFormat": "application/msword"},
            ]),
            {_CSV: ContentLengthProbe(size_bytes=4), _DOCX: ContentLengthProbe(size_bytes=9)},
        )
        report = _check(browser).compare(_record(), {"air.csv": 4, "catalog_page.pdf": 1}, [])
        self.assertEqual([item.relative_path for item in report.added], ["Description_of_Air.docx"])
        self.assertEqual(report.changed, [])
        self.assertEqual(report.deleted, [])
        self.assertEqual(report.metadata_before, {})

    def test_title_change_and_newer_file(self) -> None:
        """A new title and a file modified after download are both reported."""
        browser = _Browser(
            _catalog([{"contentUrl": _CSV, "encodingFormat": "text/csv"}], title="Air Quality Daily"),
            {_CSV: ContentLengthProbe(size_bytes=4, last_modified="2026-11-01")},
        )
        report = _check(browser).compare(_record(), {"air.csv": 4}, [])
        self.assertEqual(report.metadata_after, {"title": "Air Quality Daily"})
        self.assertEqual([item.relative_path for item in report.changed], ["air.csv"])

    def test_printed_pages_are_not_deletions(self) -> None:
        """A web-page link is printed with a title name, so its PDF is not deleted."""
        browser = _Browser(
            _catalog([
                {"contentUrl": _CSV, "encodingFormat": "text/csv"},
                {"contentUrl": _APP, "encodingFormat": "placeholder/value"},
            ]),
            {
                _CSV: ContentLengthProbe(size_bytes=4),
                _APP: ContentLengthProbe(content_type="text/html"),
            },
        )
        published = {"air.csv": 4, "Envirofacts Home.pdf": 50, "old.zip": 7}
        report = _check(browser).compare(_record(), published, [])
        self.assertEqual(report.deleted, ["old.zip"])
        self.assertEqual([item.relative_path for item in report.catalog_files], ["air.csv"])

    def test_omitted_field_is_not_compared(self) -> None:
        """A source that leaves out keywords ignores new catalog keywords."""
        dataset = {"@type": "Dataset", "name": "Air Quality", "keyword": ["ozone"], "distribution": []}
        html = (
            "<html><body><script type=\"application/ld+json\">"
            f"{json.dumps(dataset)}</script><h1>Air Quality</h1></body></html>"
        )
        browser = _Browser(html, {})
        checker = DataGovSourceCheck(
            agency="SSA",
            office="SSA",
            metadata_keys=("title", "summary"),
            fetch_page=browser.fetch,
            prober=browser,
        )
        report = checker.compare(_record(keywords="old"), {}, [])
        self.assertEqual(report.metadata_before, {})

    def test_unclassified_link_is_listed_not_added(self) -> None:
        """A link with no file type and no Content-Type is listed for review only."""
        clowder = "https://clowder.edap-cluster.com/datasets/6840b9e5"
        browser = _Browser(
            _catalog([{"contentUrl": clowder, "encodingFormat": "application/zip"}]),
            {clowder: ContentLengthProbe()},
        )
        report = _check(browser).compare(_record(), {}, [])
        self.assertEqual(report.added, [])
        self.assertEqual(report.unclassified_links, [clowder])
        self.assertIn(clowder, report.history_section("V2", "2026-12-24 09:00:00"))

    def test_pending_manual_download_is_not_added(self) -> None:
        """A large file the collector skipped for manual download is a known gap."""
        browser = _Browser(
            _catalog([{"contentUrl": _CSV, "encodingFormat": "text/csv"}]),
            {_CSV: ContentLengthProbe(size_bytes=4)},
        )
        notes = f"Skipped download (>1GB): air.csv (2.0 GB) - download manually: {_CSV}"
        report = _check(browser).compare(_record(status_notes=notes), {}, [])
        self.assertEqual(report.added, [])

    def test_manual_file_on_datalumos_is_still_compared(self) -> None:
        """Once the skipped file is uploaded, a later change to it is reported."""
        browser = _Browser(
            _catalog([{"contentUrl": _CSV, "encodingFormat": "text/csv"}]),
            {_CSV: ContentLengthProbe(size_bytes=9)},
        )
        notes = f"Skipped download (>1GB): air.csv (2.0 GB) - download manually: {_CSV}"
        report = _check(browser).compare(_record(status_notes=notes), {"air.csv": 4}, [])
        self.assertEqual([item.relative_path for item in report.changed], ["air.csv"])

    def test_inaccessible_file_is_not_offered(self) -> None:
        """A 404 file cannot be downloaded, so it is not an added file."""
        browser = _Browser(
            _catalog([{"contentUrl": _CSV, "encodingFormat": "text/csv"}]),
            {_CSV: ContentLengthProbe(access_error="HTTP 404")},
        )
        report = _check(browser).compare(_record(), {}, [])
        self.assertEqual(report.added, [])

    def test_missing_catalog_page(self) -> None:
        """HTTP 404 is a gone catalog page."""
        report = _check(_Browser("", {}, status=404)).compare(_record(), {}, [])
        self.assertTrue(report.page_gone)
        self.assertIn("404", report.unavailable_reason)

    def test_server_error_raises(self) -> None:
        """A failed fetch is a check error, not an empty catalog."""
        with self.assertRaises(RuntimeError):
            _check(_Browser("", {}, status=500)).compare(_record(), {"air.csv": 4}, [])

    def test_page_without_title_raises(self) -> None:
        """A page with no dataset title is not treated as a catalog record."""
        with self.assertRaises(RuntimeError):
            _check(_Browser("<html><body>Not found</body></html>", {})).compare(_record(), {}, [])

    def test_close_closes_the_probe_session(self) -> None:
        """The probe session opened for a check is closed with it."""
        browser = _Browser(_catalog([]), {})
        checker = _check(browser)
        checker.compare(_record(), {}, [])
        checker.close()
        self.assertTrue(browser.closed)


if __name__ == "__main__":
    unittest.main()
