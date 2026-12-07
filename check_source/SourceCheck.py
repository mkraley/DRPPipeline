"""
Generic ``check_source`` module.

Loads a published project, asks the source comparer what changed, and stores
the report. USFS is the first comparer.
"""

from __future__ import annotations

from typing import Any, Callable

from check_source.ChangeReport import ChangeReport
from check_source.SourceCheckFactory import SourceComparerNotImplemented, create_comparer
from check_source.SourceCheckPersist import (
    discard_obsolete_report,
    outcome_message,
    snapshots,
    status_values,
    store_report,
    store_snapshot,
    write_report_file,
)
from storage import Storage
from storage.StorageSQLLite import local_timestamp
from utils.Errors import record_error
from utils.Logger import Logger

STATUS_CHECK_ERROR = "source_check-error"

PublishedReader = Callable[[dict[str, Any]], dict[str, int | None]]


class SourceCheck:
    """Compare published projects with their catalogs. Implements ModuleProtocol."""

    def __init__(
        self,
        comparer: Any | None = None,
        published_reader: PublishedReader | None = None,
    ) -> None:
        """
        Args:
            comparer: Source comparer. Defaults to the one for ``Args.source``.
            published_reader: Maps a project row to DataLumos file sizes.
                Defaults to opening the published view in the browser.
        """
        self._comparer = comparer
        self._published_reader = published_reader
        self._session: Any | None = None

    def close(self) -> None:
        """Close the DataLumos browser and the source browser this run opened."""
        if self._session is not None:
            self._session.close()
            self._session = None
        closer = getattr(self._comparer, "close", None)
        if callable(closer):
            closer()

    def run(self, drpid: int) -> None:
        """
        Check one project and write the change report.

        Args:
            drpid: Project to compare.
        """
        record = Storage.get(drpid)
        if record is None:
            record_error(
                drpid,
                f"DRPID {drpid}: project not found in database",
                update_storage=False,
            )
            return
        try:
            comparer = self._resolve_comparer()
        except SourceComparerNotImplemented as exc:
            Logger.error("DRPID %s: %s", drpid, exc)
            return
        report = self._compare(drpid, record, comparer)
        if report is None:
            return
        self._save(drpid, report)

    def _resolve_comparer(self) -> Any:
        """Return the comparer for this source, creating it once per run."""
        if self._comparer is None:
            self._comparer = create_comparer()
        return self._comparer

    def _compare(self, drpid: int, record: dict[str, Any], comparer: Any) -> ChangeReport | None:
        """Return the report, or None when the comparison failed."""
        try:
            return comparer.compare(record, self._published_files(record), snapshots(drpid))
        except Exception as exc:
            record_error(
                drpid,
                f"DRPID {drpid}: source check failed: {exc}",
                status_value=STATUS_CHECK_ERROR,
            )
            return None

    def _published_files(self, record: dict[str, Any]) -> dict[str, int | None]:
        """Return DataLumos file sizes for this project."""
        if self._published_reader is not None:
            return self._published_reader(record)
        view_url = str(record.get("published_url") or "").strip()
        if not view_url:
            return {}
        from check_source.PublishedFileList import published_file_sizes
        from upload.DataLumosBrowserSession import DataLumosBrowserSession

        if self._session is None:
            self._session = DataLumosBrowserSession()
        return published_file_sizes(self._session, view_url)

    def _save(self, drpid: int, report: ChangeReport) -> None:
        """Refresh the snapshot. Write a report only when something changed."""
        checked_at = local_timestamp()
        if not report.has_changes():
            self._save_unchanged(drpid, report, checked_at)
            return
        self._save_changes(drpid, report, checked_at)

    def _save_unchanged(self, drpid: int, report: ChangeReport, checked_at: str) -> None:
        """Stamp the check time and snapshot. Keep an existing Update History."""
        discard_obsolete_report(drpid)
        store_snapshot(drpid, report)
        Storage.update_record(
            drpid,
            {
                "status": "updated_inventory",
                "last_source_check": checked_at,
                "errors": None,
            },
        )
        Logger.info("DRPID %s: %s", drpid, outcome_message(report))

    def _save_changes(self, drpid: int, report: ChangeReport, checked_at: str) -> None:
        """Append this check to Update History, refresh the snapshot, and set status."""
        record = Storage.get(drpid) or {}
        text = store_report(drpid, report, checked_at, str(record.get("published_url") or ""))
        folder = write_report_file(drpid, text)
        if folder is None:
            record_error(
                drpid,
                f"DRPID {drpid}: could not write Update History.txt",
                status_value=STATUS_CHECK_ERROR,
            )
            return
        if not report.page_gone:
            store_snapshot(drpid, report)
        Storage.update_record(drpid, status_values(report, checked_at, folder))
        Logger.info("DRPID %s: %s", drpid, outcome_message(report))
        for note in report.change_notes():
            Logger.info("DRPID %s: changed %s", drpid, note)
