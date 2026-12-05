"""
USFS comparer for ``check_source``.

Fetches the catalog and metadata pages, not the publication files.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from check_source.CatalogDiff import diff_catalog
from check_source.ChangeReport import CatalogFile, ChangeReport
from check_source.HttpFileProbe import HttpFileProbe
from check_source.UsfsCatalogRead import metadata_from_pages, metadata_url, publication_files
from collectors.UsfsPageDownloader import UsfsPageDownloader
from collectors.UsfsPageFetch import fetch_usfs_page_body
from storage.SourceSnapshotStore import SnapshotFile

PageFetch = Callable[[str], tuple[int, str, bool]]
FileProbe = Callable[[str], tuple[int | None, str | None]]


class UsfsSourceCheck:
    """Compare one USFS catalog page with the stored project and DataLumos files."""

    def __init__(
        self,
        fetch_page: PageFetch | None = None,
        probe: FileProbe | None = None,
    ) -> None:
        """
        Args:
            fetch_page: ``(url) -> (status, html, logical_404)``. Defaults to the
                collector's HTTP fetch with a Playwright fallback.
            probe: ``(url) -> (content_length, YYYY-MM-DD)``. Defaults to HEAD.
        """
        self._fetch_page = fetch_page or self._fetch_with_browser
        self._probe = probe or HttpFileProbe().probe
        self._downloader: UsfsPageDownloader | None = None

    def close(self) -> None:
        """Close the Playwright browser when this check opened one."""
        if self._downloader is not None:
            self._downloader.close()
            self._downloader = None

    def compare(
        self,
        record: dict[str, Any],
        published_files: dict[str, int | None],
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
        status, html, logical_404 = self._fetch_page(source_url)
        if _page_gone(status, html, logical_404):
            return ChangeReport(
                page_gone=True,
                unavailable_reason=f"HTTP {status}" if status else "catalog page unavailable",
            )
        if status != 200 or not html:
            raise RuntimeError(f"Failed to fetch USFS catalog page (status={status}): {source_url}")
        meta_html = self._fetch_metadata(source_url)
        fresh = metadata_from_pages(html, meta_html, source_url)
        files = self._with_probes(publication_files(html, source_url), snapshot)
        return diff_catalog(
            _stored_metadata(record),
            fresh,
            files,
            published_files,
            snapshot,
            str(record.get("download_date") or ""),
        )

    def _fetch_metadata(self, source_url: str) -> str:
        """Return FGDC HTML, or empty when the catalog has no RDS id."""
        url = metadata_url(source_url)
        if not url:
            return ""
        status, html, logical_404 = self._fetch_page(url)
        if logical_404 or status != 200:
            raise RuntimeError(f"Failed to fetch USFS metadata page (status={status}): {url}")
        return html

    def _with_probes(
        self,
        files: list[CatalogFile],
        snapshot: list[SnapshotFile],
    ) -> list[CatalogFile]:
        """HEAD files whose catalog page did not give a comparable size."""
        previous = {item.relative_path: item for item in snapshot}
        probed: list[CatalogFile] = []
        for item in files:
            if not _needs_probe(item, previous.get(item.relative_path)):
                probed.append(item)
                continue
            length, modified = self._probe(item.source_url)
            probed.append(
                CatalogFile(
                    relative_path=item.relative_path,
                    source_url=item.source_url,
                    size_bytes=item.size_bytes if item.size_bytes is not None else length,
                    last_modified=modified,
                    size_comparable=item.size_comparable,
                )
            )
        return probed


    def _fetch_with_browser(self, url: str) -> tuple[int, str, bool]:
        """Fetch one page, opening Playwright when HTTP fails."""
        if self._downloader is None:
            self._downloader = UsfsPageDownloader(headless=True)
        status, body, _content_type, logical_404 = fetch_usfs_page_body(url, self._downloader)
        return status, body or "", bool(logical_404)


def _page_gone(status: int, html: str, logical_404: bool) -> bool:
    """Return True when the catalog URL is no longer a project page."""
    if logical_404 or status == 404:
        return True
    return status == 200 and not html.strip()


def _stored_metadata(record: dict[str, Any]) -> dict[str, str]:
    """Copy comparable metadata fields off the projects row."""
    keys = (
        "title",
        "summary",
        "keywords",
        "time_start",
        "time_end",
        "data_types",
        "geographic_coverage",
        "principal_investigators",
    )
    return {key: str(record.get(key) or "") for key in keys}


def _needs_probe(item: CatalogFile, prior: SnapshotFile | None) -> bool:
    """Return True when HEAD might distinguish a file the catalog size cannot."""
    if not item.size_comparable or item.size_bytes is not None:
        return False
    if prior is not None and prior.size_bytes is not None:
        return False
    return True
