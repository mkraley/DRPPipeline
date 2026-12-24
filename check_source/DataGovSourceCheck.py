"""
Data.gov comparer for ``check_source`` (EPA and SSA catalogs).

Fetches the catalog page and probes the data files; nothing is downloaded.
No browser is opened, because the check already runs the DataLumos browser
and Playwright's sync API allows one instance per thread.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import requests

from check_source.CatalogDiff import diff_catalog
from check_source.ChangeReport import ChangeReport
from check_source.ChromeHeadProbe import ChromeHeadProbe
from check_source.DataGovCatalogRead import (
    METADATA_KEYS,
    DataGovCatalogFiles,
    catalog_metadata,
    without_page_files,
)
from check_source.PendingManualDownloads import without_pending_manual_downloads
from collectors.DataGovMetadataExtractor import parse_catalog_page
from storage.SourceSnapshotStore import SnapshotFile
from utils.url_utils import BROWSER_HEADERS

PageFetch = Callable[[str], tuple[int, str]]
_FETCH_TIMEOUT_SEC = 120
_GONE_STATUSES = frozenset({404, 410})


class DataGovSourceCheck:
    """Compare one catalog.data.gov dataset with the stored project and DataLumos files."""

    def __init__(
        self,
        *,
        agency: str,
        office: str,
        metadata_keys: tuple[str, ...] = METADATA_KEYS,
        fetch_page: PageFetch | None = None,
        prober: Any | None = None,
    ) -> None:
        """
        Args:
            agency: Agency label the source's collector writes.
            office: Office label the source's collector writes.
            metadata_keys: Project fields to compare with the catalog.
            fetch_page: ``(url) -> (status, html)``. Defaults to an HTTP GET.
            prober: Object with ``probe_download(url)`` and ``close()``.
                Defaults to a Chrome-impersonated HEAD session.
        """
        self._agency = agency
        self._office = office
        self._metadata_keys = metadata_keys
        self._fetch_page = fetch_page or _http_get
        self._prober = prober or ChromeHeadProbe()

    def close(self) -> None:
        """Close the probe session."""
        self._prober.close()

    def compare(
        self,
        record: dict[str, Any],
        published_files: dict[str, Any],
        snapshot: list[SnapshotFile],
    ) -> ChangeReport:
        """
        Read the catalog and return the difference from what we published.

        Args:
            record: Projects row, including ``source_url``.
            published_files: DataLumos file name to size in bytes.
            snapshot: Catalog files stored after the previous check.

        Returns:
            Change report. A missing catalog page sets ``page_gone``.
        """
        source_url = str(record.get("source_url") or "").strip()
        status, html = self._fetch_page(source_url)
        if status in _GONE_STATUSES:
            return ChangeReport(page_gone=True, unavailable_reason=f"HTTP {status}")
        if status != 200 or not html:
            raise RuntimeError(f"Failed to fetch catalog page (status={status}): {source_url}")
        parsed = parse_catalog_page(html, source_url, agency=self._agency, office=self._office)
        if not parsed.get("title"):
            raise RuntimeError(f"Catalog page has no dataset title: {source_url}")
        return self._diff(record, parsed, published_files, snapshot)

    def _diff(
        self,
        record: dict[str, Any],
        parsed: dict[str, Any],
        published_files: dict[str, Any],
        snapshot: list[SnapshotFile],
    ) -> ChangeReport:
        """Compare the parsed catalog with the project row and published files."""
        listing = DataGovCatalogFiles(self._prober).read(parsed)
        names = {item.relative_path for item in listing.files}
        published = without_page_files(published_files, listing.has_page_files, names)
        report = diff_catalog(
            {key: str(record.get(key) or "") for key in self._metadata_keys},
            catalog_metadata(parsed, self._metadata_keys),
            listing.files,
            published,
            snapshot,
            str(record.get("download_date") or ""),
        )
        report.unclassified_links = list(listing.unclassified)
        return without_pending_manual_downloads(
            report, record.get("status_notes"), published_files
        )


def _http_get(url: str) -> tuple[int, str]:
    """
    Return the status and body of a catalog page.

    Connection failures raise, so they are check errors rather than a gone page.
    """
    response = requests.get(url, headers=BROWSER_HEADERS, timeout=_FETCH_TIMEOUT_SEC)
    return response.status_code, response.text
