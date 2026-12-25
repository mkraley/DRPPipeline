"""
Collect the files a source check marked added or changed.

Every source uses this path. The collector reprints its own page files and
downloads the subset. A subset past the usual 1 GiB budget is deferred the
same way a first collect defers it, with a refresh status.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from check_source.SourceCheckPersist import sqlite_connection, write_report_into
from collectors.BudgetedDownload import BudgetedDownload
from collectors.PlannedFile import PlannedFile
from collectors.RefreshRecord import refresh_record_values
from storage import Storage
from storage.SourceChangeStore import SourceChangeRow, SourceChangeStore
from utils.refresh_history import refresh_collect_date, stamp_latest_history_date
from utils.Args import Args
from utils.Errors import record_error
from utils.Logger import Logger
from utils.file_utils import create_output_folder, sanitize_filename
from utils.inventory_status import classify_collected_status

STATUS_COLLECTED_REFRESH = "collected - refresh"
STATUS_COLLECTED_LARGE_REFRESH = "collected - large - refresh"
STATUS_COLLECTED_XLARGE_REFRESH = "collected - xlarge - refresh"
_REFRESH_STATUS = {
    "collected": STATUS_COLLECTED_REFRESH,
    "collected - large": STATUS_COLLECTED_LARGE_REFRESH,
    "collected - xlarge": STATUS_COLLECTED_XLARGE_REFRESH,
}


class RefreshCollect:
    """Download a source check's added and changed files for any collector."""

    def __init__(self, collector: Any) -> None:
        """
        Args:
            collector: Source collector. It downloads the subset and may reprint pages.
        """
        self._collector = collector

    def collect(self, url: str, drpid: int, record: dict[str, Any]) -> dict[str, Any]:
        """
        Refresh one project from its stored source-check report.

        Args:
            url: Catalog URL.
            drpid: Project DRPID.
            record: Projects row. Identity fields stay; catalog metadata is updated.

        Returns:
            An empty dict. This path writes status itself.
        """
        if not getattr(self._collector, "_supports_refresh_download", False):
            record_error(
                drpid,
                f"DRPID {drpid}: collect --refresh download is not implemented for this source",
            )
            return {}
        report = _load_report(drpid)
        if report is None:
            record_error(drpid, f"DRPID {drpid}: collect --refresh found no source check report")
            return {}
        folder = create_output_folder(Path(Args.base_output_dir), drpid, recreate=True)
        if folder is None:
            record_error(drpid, f"DRPID {drpid}: collect --refresh could not create the output folder")
            return {}
        files = _planned(report)
        self._collector.reprint_refresh_pages(drpid, folder, url)
        notes, failed, deferred = _download(self._collector, drpid, folder, files)
        collect_date = refresh_collect_date()
        report = _stamp_report(drpid, report, collect_date)
        write_report_into(folder, report.report_text)
        if failed:
            return {}
        _mark_collected(
            drpid, record, report, folder, files, notes, collect_date, deferred=deferred
        )
        Logger.info("DRPID %s: collect --refresh saved %s file(s)", drpid, len(files))
        return {}


def _load_report(drpid: int) -> SourceChangeRow | None:
    """Return the source-check report for this project."""
    return SourceChangeStore(sqlite_connection()).get(drpid)


def _stamp_report(drpid: int, report: SourceChangeRow, collect_date: str) -> SourceChangeRow:
    """Store the history text with the collect date on the latest section."""
    stamped = stamp_latest_history_date(report.report_text, collect_date)
    updated = SourceChangeRow(
        drpid=report.drpid,
        page_gone=report.page_gone,
        unavailable_reason=report.unavailable_reason,
        metadata=report.metadata,
        added=report.added,
        changed=report.changed,
        deleted=report.deleted,
        report_text=stamped,
        checked_at=report.checked_at,
    )
    SourceChangeStore(sqlite_connection()).replace(updated)
    return updated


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


def _download(
    collector: Any,
    drpid: int,
    folder: Path,
    files: list[PlannedFile],
) -> tuple[list[str], bool, bool]:
    """Download the subset. A budget deferral is not a failure."""
    notes, deferred = collector.download_refresh_files(drpid, folder, files)
    failed = any(str(note).startswith("Download failed") for note in notes)
    return [str(note) for note in notes], failed, bool(deferred)


def _mark_collected(
    drpid: int,
    record: dict[str, Any],
    report: SourceChangeRow,
    folder: Path,
    files: list[PlannedFile],
    notes: list[str],
    collect_date: str,
    *,
    deferred: bool,
) -> None:
    """Set the refresh status and store the new metadata and inventory."""
    status = _refresh_status(files, deferred=deferred)
    if status != STATUS_COLLECTED_REFRESH:
        BudgetedDownload().commit_inventory(drpid, folder, files)
    Storage.update_record(
        drpid,
        refresh_record_values(
            record, report, str(folder), status, notes, collect_date
        ),
    )


def _refresh_status(files: list[PlannedFile], *, deferred: bool) -> str:
    """Map the subset's catalog size onto a refresh status."""
    known = sum(item.size_bytes or 0 for item in files)
    has_unknown = deferred and any(item.size_bytes is None for item in files)
    base = classify_collected_status(known, has_unknown_size=has_unknown)
    return _REFRESH_STATUS[base]
