"""
Download only the USFS files a source check marked added or changed.

The three page PDFs are reprinted. ``datalumos_id``, ``published_url``, and
``download_date`` are left as they are.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from check_source.SourceCheckPersist import sqlite_connection, write_report_into
from collectors.PlannedFile import PlannedFile
from collectors.UsfsMetadataExtractor import (
    fileindex_url_for_rds_id,
    metadata_url_for_rds_id,
    rds_id_from_source_url,
)
from storage import Storage
from storage.SourceChangeStore import SourceChangeRow, SourceChangeStore
from utils.Errors import record_error
from utils.Logger import Logger
from utils.file_utils import create_output_folder, sanitize_filename
from utils.Args import Args

STATUS_COLLECTED_REFRESH = "collected - refresh"


class UsfsRefreshCollect:
    """Reprint USFS page PDFs and download the source-check file subset."""

    def __init__(self, collector: Any) -> None:
        """
        Args:
            collector: USFS collector that already owns a page downloader.
        """
        self._collector = collector

    def collect(self, url: str, drpid: int, record: dict[str, Any]) -> dict[str, Any]:
        """
        Refresh one project from its stored source-check report.

        Args:
            url: Catalog URL.
            drpid: Project DRPID.
            record: Projects row. Accepted so the collector signature stays shared.

        Returns:
            An empty dict. Status is written here so a normal collect merge
            does not replace it with ``collected``.
        """
        del record
        report = _load_report(drpid)
        if report is None:
            record_error(drpid, f"DRPID {drpid}: collect --refresh found no source check report")
            return {}
        folder = create_output_folder(Path(Args.base_output_dir), drpid, recreate=True)
        if folder is None:
            record_error(drpid, f"DRPID {drpid}: collect --refresh could not create the output folder")
            return {}
        self._reprint_pages(drpid, folder, url)
        notes, skipped = self._download_changes(drpid, folder, report)
        if _download_failed(notes, skipped):
            _record_skipped(drpid, notes, skipped)
            return {}
        write_report_into(folder, report.report_text)
        _mark_collected(drpid, folder, notes)
        Logger.info("DRPID %s: collect --refresh saved %s file(s)", drpid, len(_planned(report)))
        return {}

    def _reprint_pages(self, drpid: int, folder: Path, catalog_url: str) -> None:
        """Print the catalog, metadata, and file-index pages."""
        rds_id = rds_id_from_source_url(catalog_url)
        links = {
            "metadata_url": metadata_url_for_rds_id(rds_id) if rds_id else "",
            "fileindex_url": fileindex_url_for_rds_id(rds_id) if rds_id else "",
        }
        self._collector._save_page_pdfs(
            drpid,
            self._collector._page_downloader,
            folder,
            catalog_url,
            links,
        )

    def _download_changes(
        self,
        drpid: int,
        folder: Path,
        report: SourceChangeRow,
    ) -> tuple[list[str], bool]:
        """Download added and changed publication files."""
        notes, _total, _exts, skipped = self._collector._process_publication_files(
            drpid,
            self._collector._page_downloader,
            folder,
            _as_publication_tuples(_planned(report)),
        )
        return list(notes), bool(skipped)


def _load_report(drpid: int) -> SourceChangeRow | None:
    """Return the source-check report for this project."""
    return SourceChangeStore(sqlite_connection()).get(drpid)


def _planned(report: SourceChangeRow) -> list[PlannedFile]:
    """Return the added and changed files, using the URL's file name."""
    return [_planned_file(item) for item in [*report.added, *report.changed]]


def _planned_file(item: dict[str, Any]) -> PlannedFile:
    """Build one download from a source-check file entry."""
    url = str(item.get("source_url") or "")
    size = item.get("size_bytes")
    return PlannedFile(
        relative_path=_download_name(url, str(item.get("relative_path") or "")),
        source_url=url,
        size_bytes=size if isinstance(size, int) else None,
    )


def _download_name(url: str, relative_path: str) -> str:
    """Return the catalog file name, keeping an HTML suffix for PDF conversion."""
    leaf = Path(unquote(urlparse(url).path)).name
    if leaf:
        return sanitize_filename(leaf)
    return sanitize_filename(relative_path)


def _as_publication_tuples(
    files: list[PlannedFile],
) -> list[tuple[str, str, int | None]]:
    """Match the tuple shape ``_process_publication_files`` already accepts."""
    return [(item.relative_path, item.source_url, item.size_bytes) for item in files]


def _download_failed(notes: list[str], skipped: bool) -> bool:
    """Return True when a file failed or was left for the size budget."""
    return skipped or any(note.startswith("Download failed") for note in notes)


def _record_skipped(drpid: int, notes: list[str], skipped: bool) -> None:
    """Record a budget deferral. A failed download was already recorded."""
    if not skipped or any(note.startswith("Download failed") for note in notes):
        return
    detail = "; ".join(notes) or "a file is over 1 GB"
    record_error(drpid, f"DRPID {drpid}: collect --refresh deferred {detail}")


def _mark_collected(drpid: int, folder: Path, notes: list[str]) -> None:
    """Set the refresh status without touching the published identity or download date."""
    values: dict[str, Any] = {
        "status": STATUS_COLLECTED_REFRESH,
        "folder_path": str(folder),
        "errors": None,
    }
    if notes:
        values["status_notes"] = "\n".join(notes)
    Storage.update_record(drpid, values)
