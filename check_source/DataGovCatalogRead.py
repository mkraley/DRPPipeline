"""
Read a Data.gov catalog page into comparable metadata and file names.

Files are named the way ``DataGovCollector`` names them, so the first check
can match them with the DataLumos file list. Pages the collector prints to
PDF (HTML resources and links that serve a web page) are named from the
page title at print time. Their names cannot be predicted, so they are not
compared, and published page files are left out of the deletion check.

Example:
    listing = DataGovCatalogFiles(ChromeHeadProbe()).read(parsed)
    names = {item.relative_path for item in listing.files}
    published = without_page_files(published, listing.has_page_files, names)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from check_source.ChangeReport import CatalogFile
from collectors.DataGovFileDownloader import destination_filename, prefer_socrata_export_files
from collectors.DataGovMetadataExtractor import DataGovDownloadFile
from collectors.DataGovWebPageLinks import split_web_page_links
from utils.Logger import Logger

# The collector recomputes data types from file extensions and rewrites
# geographic coverage, so only fields it stores as parsed are compared.
METADATA_KEYS = ("title", "summary", "keywords", "time_start", "time_end")
_PAGE_FILE_SUFFIXES = frozenset({".pdf", ".html", ".htm", ".json"})


def catalog_metadata(
    parsed: dict[str, Any],
    keys: tuple[str, ...] = METADATA_KEYS,
) -> dict[str, str]:
    """
    Return the non-empty comparable metadata fields from a parsed catalog page.

    Args:
        parsed: Output of ``parse_catalog_page``.
        keys: Fields to compare for this source.
    """
    return {
        key: str(parsed[key]).strip()
        for key in keys
        if str(parsed.get(key) or "").strip()
    }


def without_page_files(
    published: dict[str, Any],
    has_page_files: bool,
    catalog_names: set[str],
) -> dict[str, Any]:
    """
    Drop published printed pages that no catalog file name explains.

    Args:
        published: DataLumos file name to size.
        has_page_files: True when the catalog lists pages the collector prints.
        catalog_names: File names built from the catalog's data files.

    Returns:
        ``published`` unchanged when there are no page files; otherwise a copy
        without PDF, HTML, and JSON names that are not catalog data files.
    """
    if not has_page_files:
        return published
    return {
        name: size
        for name, size in published.items()
        if name in catalog_names or PurePosixPath(name).suffix.lower() not in _PAGE_FILE_SUFFIXES
    }


@dataclass
class CatalogFileList:
    """Data files to compare and whether the catalog also lists printed pages."""

    files: list[CatalogFile] = field(default_factory=list)
    has_page_files: bool = False


class DataGovCatalogFiles:
    """Build the comparable data-file list for one parsed catalog page."""

    def __init__(self, prober: Any) -> None:
        """
        Args:
            prober: Object with ``probe_download(url) -> ContentLengthProbe``.
        """
        self._prober = prober

    def read(self, parsed: dict[str, Any]) -> CatalogFileList:
        """
        Return the catalog's data files with probed sizes and dates.

        Args:
            parsed: Output of ``parse_catalog_page``.
        """
        entries = list(parsed.get("_download_files") or [])
        split = split_web_page_links(self._prober, entries, {}, {})
        files = [
            item
            for entry in prefer_socrata_export_files(split.files)
            if (item := self._catalog_file(entry)) is not None
        ]
        has_pages = bool(parsed.get("_html_resources") or split.web_pages)
        return CatalogFileList(files=files, has_page_files=has_pages)

    def _catalog_file(self, entry: DataGovDownloadFile) -> CatalogFile | None:
        """Probe one data file; inaccessible files are not offered for download."""
        probe = self._prober.probe_download(entry.url)
        if probe.access_error:
            Logger.info("Catalog file not accessible (%s): %s", probe.access_error, entry.url)
            return None
        size = probe.size_bytes if probe.size_bytes is not None else entry.size_bytes
        return CatalogFile(
            relative_path=destination_filename(entry),
            source_url=entry.url,
            size_bytes=size,
            last_modified=probe.last_modified,
        )
