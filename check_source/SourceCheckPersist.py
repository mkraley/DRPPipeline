"""
Write a source-check report to SQLite and the project folder.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from check_source.ChangeReport import ChangeReport
from storage import Storage
from storage.SourceChangeStore import SourceChangeRow, SourceChangeStore
from storage.SourceSnapshotStore import SnapshotFile, SourceSnapshotStore
from utils.Args import Args
from utils.file_utils import create_output_folder

_REPORT_NAME = "Update History.txt"
_VERSION_IN_URL = re.compile(r"/version/V(\d+)", re.IGNORECASE)
_VERSION_IN_HISTORY = re.compile(r"^Changes in V(\d+)\b", re.MULTILINE)


def discard_obsolete_report(drpid: int) -> None:
    """Remove a pre-history report. A real Update History row is left in place."""
    store = SourceChangeStore(sqlite_connection())
    existing = store.get(drpid)
    if existing is None or _VERSION_IN_HISTORY.search(existing.report_text):
        return
    store.delete(drpid)


def store_report(drpid: int, report: ChangeReport, checked_at: str, published_url: str) -> str:
    """Append this check to the Update History and return the full text."""
    store = SourceChangeStore(sqlite_connection())
    prior = _history_text(store.get(drpid))
    version = next_history_version(published_url, prior)
    section = report.history_section(version, checked_at)
    text = f"{prior.rstrip()}\n\n{section}" if prior.strip() else section
    store.replace(
        SourceChangeRow(
            drpid=drpid,
            page_gone=report.page_gone,
            unavailable_reason=report.unavailable_reason,
            metadata={"before": report.metadata_before, "after": report.metadata_after},
            added=[_file_dict(item) for item in report.added],
            changed=[_file_dict(item) for item in report.changed],
            deleted=list(report.deleted),
            report_text=text,
            checked_at=checked_at,
        )
    )
    return text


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


def next_history_version(published_url: str, existing_text: str) -> str:
    """Return the next ``V`` number after the published URL and any saved sections."""
    published = _version_number(published_url)
    mentioned = [int(value) for value in _VERSION_IN_HISTORY.findall(existing_text or "")]
    return f"V{max([published, *mentioned]) + 1}"


def write_report_into(folder: Path, text: str) -> None:
    """Write ``Update History.txt`` into a folder collect has already created."""
    (folder / _REPORT_NAME).write_text(text, encoding="utf-8-sig")


def write_report_file(drpid: int, text: str) -> Path | None:
    """Recreate the project folder and write ``Update History.txt``."""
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


def outcome_message(report: ChangeReport) -> str:
    """Return the log line for a completed check."""
    if report.page_gone:
        reason = report.unavailable_reason or "catalog page unavailable"
        return f"catalog page unavailable ({reason})"
    if not report.has_changes():
        return "no differences found"
    return "differences found: " + ", ".join(_difference_counts(report))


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


def _difference_counts(report: ChangeReport) -> list[str]:
    """Count each kind of difference that is present."""
    counts = {
        "metadata": len(report.metadata_before),
        "added": len(report.added),
        "changed": len(report.changed),
        "deleted": len(report.deleted),
    }
    return [f"{name} {count}" for name, count in counts.items() if count]


def _history_text(existing: SourceChangeRow | None) -> str:
    """Return saved history, ignoring a report written before this file format."""
    if existing is None or not _VERSION_IN_HISTORY.search(existing.report_text):
        return ""
    return existing.report_text


def _version_number(url: str) -> int:
    """Return the published version number, or 1 when the URL has none."""
    match = _VERSION_IN_URL.search(url or "")
    if match is None:
        return 1
    return int(match.group(1))


def _file_dict(item: Any) -> dict[str, Any]:
    """Serialize one catalog file for ``source_changes``."""
    return {
        "relative_path": item.relative_path,
        "source_url": item.source_url,
        "size_bytes": item.size_bytes,
        "last_modified": item.last_modified,
    }
