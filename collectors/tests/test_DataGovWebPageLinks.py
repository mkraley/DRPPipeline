"""Tests for DataGovWebPageLinks web-page link detection."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from collectors.ContentLengthProbe import ContentLengthProbe
from collectors.DataGovMetadataExtractor import DataGovDownloadFile
from collectors.DataGovWebPageLinks import (
    has_catalog_format,
    is_html_content_type,
    split_web_page_links,
    url_names_known_file_type,
)

_APP_URL = "https://enviro.epa.gov/enviro/em4ef.home"
_CSV_URL = "https://www.epa.gov/data/air.csv"
_API_URL = "https://example.gov/api/download?format=csv"


def _entry(
    url: str, size_bytes: int | None = None, fmt: str = "placeholder/value"
) -> DataGovDownloadFile:
    """Build a catalog entry for ``url``."""
    return DataGovDownloadFile(
        label="x",
        url=url,
        filename=url.rsplit("/", 1)[-1],
        size_bytes=size_bytes,
        fmt=fmt,
    )


class TestUrlNamesKnownFileType(unittest.TestCase):
    """Tests for url_names_known_file_type."""

    def test_data_and_document_suffixes_are_known(self) -> None:
        """CSV, Word, and zip URLs name a file type."""
        for url in (_CSV_URL, "https://x.gov/a/report.docx", "https://x.gov/b.zip?x=1"):
            self.assertTrue(url_names_known_file_type(url), url)

    def test_web_app_and_bare_paths_are_unknown(self) -> None:
        """Web-app suffixes, HTML, and suffix-less paths are not file types."""
        for url in (_APP_URL, "https://x.gov/search.aspx", _API_URL, "https://x.gov/a.html"):
            self.assertFalse(url_names_known_file_type(url), url)


class TestIsHtmlContentType(unittest.TestCase):
    """Tests for is_html_content_type."""

    def test_html_types_with_parameters(self) -> None:
        """HTML and XHTML match regardless of case and charset."""
        self.assertTrue(is_html_content_type("text/html; charset=utf-8"))
        self.assertTrue(is_html_content_type("Application/XHTML+XML"))

    def test_non_html_and_missing(self) -> None:
        """Data types, None, and non-strings do not match."""
        self.assertFalse(is_html_content_type("text/csv"))
        self.assertFalse(is_html_content_type(None))
        self.assertFalse(is_html_content_type(MagicMock()))  # type: ignore[arg-type]


class TestHasCatalogFormat(unittest.TestCase):
    """Tests for has_catalog_format."""

    def test_page_placeholders_are_not_formats(self) -> None:
        """Blank, FILE, and URL-ending badges are placeholders."""
        self.assertFalse(has_catalog_format("", "https://github.com/USEPA/CMAQ"))
        self.assertFalse(has_catalog_format("FILE", "https://doi.org/10.15139/S3/GL41QC"))
        self.assertFalse(
            has_catalog_format("1388", "https://doi.org/10.5281/zenodo.13883210")
        )

    def test_real_formats(self) -> None:
        """Catalog formats that do not echo the URL count as labels."""
        self.assertTrue(has_catalog_format("placeholder/value", _APP_URL))
        self.assertTrue(has_catalog_format("API", "https://x.gov/service"))


class TestSplitWebPageLinks(unittest.TestCase):
    """Tests for split_web_page_links."""

    def test_html_response_becomes_web_page(self) -> None:
        """A suffix-less link answering with HTML moves to the web pages."""
        downloader = MagicMock()
        downloader.probe_download.return_value = ContentLengthProbe(
            size_bytes=900, content_type="text/html;charset=UTF-8"
        )
        split = split_web_page_links(downloader, [_entry(_APP_URL)], {}, {})
        self.assertEqual(split.files, [])
        self.assertEqual([page.url for page in split.web_pages], [_APP_URL])
        self.assertEqual(split.skipped, [])

    def test_unlabeled_html_response_is_skipped(self) -> None:
        """A link with no format label that answers with HTML is skipped."""
        downloader = MagicMock()
        downloader.probe_download.return_value = ContentLengthProbe(
            content_type="text/html"
        )
        doi = "https://doi.org/10.5281/zenodo.13883210"
        split = split_web_page_links(downloader, [_entry(doi, fmt="1388")], {}, {})
        self.assertEqual((split.files, split.web_pages), ([], []))
        self.assertEqual([entry.url for entry in split.skipped], [doi])

    def test_known_file_type_is_not_probed(self) -> None:
        """URLs that name a file type stay files without a probe."""
        downloader = MagicMock()
        split = split_web_page_links(downloader, [_entry(_CSV_URL)], {}, {})
        self.assertEqual([entry.url for entry in split.files], [_CSV_URL])
        self.assertEqual(split.web_pages, [])
        downloader.probe_download.assert_not_called()

    def test_non_html_response_stays_file_and_caches_size(self) -> None:
        """A suffix-less data link stays a file and its size is cached."""
        downloader = MagicMock()
        downloader.probe_download.return_value = ContentLengthProbe(
            size_bytes=1234, content_type="text/csv"
        )
        sizes: dict[str, int | None] = {}
        split = split_web_page_links(downloader, [_entry(_API_URL)], sizes, {})
        self.assertEqual([entry.url for entry in split.files], [_API_URL])
        self.assertEqual(split.web_pages, [])
        self.assertEqual(sizes, {_API_URL: 1234})

    def test_catalog_size_is_not_overridden(self) -> None:
        """A catalog-listed size is left for the size probe to use."""
        downloader = MagicMock()
        downloader.probe_download.return_value = ContentLengthProbe(size_bytes=1)
        sizes: dict[str, int | None] = {}
        split_web_page_links(downloader, [_entry(_API_URL, size_bytes=50)], sizes, {})
        self.assertEqual(sizes, {})

    def test_access_error_is_cached(self) -> None:
        """A 404 probe stays a file and records the access error."""
        downloader = MagicMock()
        downloader.probe_download.return_value = ContentLengthProbe(
            access_error="HTTP 404 Not Found"
        )
        sizes: dict[str, int | None] = {}
        errors: dict[str, str] = {}
        split = split_web_page_links(downloader, [_entry(_API_URL)], sizes, errors)
        self.assertEqual(len(split.files), 1)
        self.assertEqual(errors, {_API_URL: "HTTP 404 Not Found"})
        self.assertEqual(sizes, {_API_URL: None})


if __name__ == "__main__":
    unittest.main()
