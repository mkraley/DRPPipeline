"""
Write a source-check report to SQLite and the project folder.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from check_source.ChangeReport import ChangeReport
from storage import Storage
from storage.SourceChangeStore import SourceChangeRow, SourceChangeStore
from storage.SourceSnapshotStore import SnapshotFile, SourceSnapshotStore
from utils.Args import Args
from utils.file_utils import create_output_folder

_REPORT_NAME = "source_changes.txt"


def store_report(drpid: int, report: ChangeReport, checked_at: str) -> None:
    """Replace the source_changes row for this project."""
    SourceChangeStore(sqlite_connection()).replace(
        SourceChangeRow(
            drpid=drpid,
            page_gone=report.page_gone,
            unavailable_reason=report.unavailable_reason,
            metadata={"before": report.metadata_before, "after": report.metadata_after},
            added=[_file_dict(item) for item in report.added],
            changed=[_file_dict(item) for item in report.changed],
            deleted=list(report.deleted),
            report_text=report.render(),
            checked_at=checked_at,
        )
    )


def store_snapshot(drpid: int, report: ChangeReport) -> None:
    """Remember the catalog file list this check accepted."""
    SourceSnapshotStore(sqlite_connection()).replace(
        drpid,
        [
            SnapshotFile(
                relative_path=item.relative_path,
                source_url=item.source_url,
                size_bytes=item.size_bytes,
                last_modified=item.last_modified,
            )
            for item in report.catalog_files
        ],
    )


def write_report_file(drpid: int, text: str) -> Path | None:
    """Recreate the project folder and write ``source_changes.txt``."""
    folder = create_output_folder(Path(Args.base_output_dir), drpid, recreate=True)
    if folder is None:
        return None
    (folder / _REPORT_NAME).write_text(text, encoding="utf-8-sig")
    return folder


def status_values(report: ChangeReport, checked_at: str, folder: Path) -> dict[str, Any]:
    """Fields written on the projects row after a completed check."""
    return {
        "status": outcome_status(report),
        "last_source_check": checked_at,
        "folder_path": str(folder),
        "errors": None,
    }


def outcome_status(report: ChangeReport) -> str:
    """Return the status this report produces."""
    if report.page_gone:
        return "source_unavailable"
    if report.has_changes():
        return "source_changed"
    return "updated_inventory"


def snapshots(drpid: int) -> list[SnapshotFile]:
    """Return the catalog file list stored for this project."""
    return SourceSnapshotStore(sqlite_connection()).list_for_project(drpid)


def sqlite_connection() -> Any:
    """Return the open SQLite connection."""
    from storage.StorageSQLLite import StorageSQLLite

    instance = getattr(Storage, "_instance", None)
    if not isinstance(instance, StorageSQLLite):
        raise TypeError("source check requires StorageSQLLite.")
    return instance.sqlite_connection()


def _file_dict(item: Any) -> dict[str, Any]:
    """Serialize one catalog file for ``source_changes``."""
    return {
        "relative_path": item.relative_path,
        "source_url": item.source_url,
        "size_bytes": item.size_bytes,
        "last_modified": item.last_modified,
    }
