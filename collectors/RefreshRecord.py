"""
Database fields written when ``collect --refresh`` finishes.

The new catalog metadata replaces the stored values so upload can post them.
File count and size keep the archived copies, the dated folder, and this
update's Update History file. Files the catalog dropped stay counted,
because they are left on DataLumos.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from collectors.PlannedFile import is_generated_sidecar
from storage.SourceChangeStore import SourceChangeRow
from utils.file_utils import format_file_size, parse_file_size_to_bytes
from utils.refresh_history import HISTORY_NAME

_METADATA_COLUMNS = frozenset({
    "title",
    "summary",
    "keywords",
    "time_start",
    "time_end",
    "data_types",
    "geographic_coverage",
    "principal_investigators",
})


def refresh_record_values(
    record: dict[str, Any],
    report: SourceChangeRow,
    folder: str,
    status: str,
    notes: list[str],
    collect_date: str,
) -> dict[str, Any]:
    """
    Return the projects-row update for a finished refresh collect.

    Args:
        record: Projects row before the refresh.
        report: Source-check report, with the collect-date history text.
        folder: Recreated project folder.
        status: Refresh collected status.
        notes: Download notes, stored when any file was deferred.
        collect_date: Date this refresh was collected, ``YYYY-MM-DD``.
    """
    values: dict[str, Any] = {
        "status": status,
        "folder_path": folder,
        "errors": None,
        "refresh_collect_date": collect_date,
    }
    values.update(metadata_after(report))
    count, size = refreshed_inventory(record, report, Path(folder))
    values["num_files"] = count
    values["file_size"] = size
    if notes:
        values["status_notes"] = "\n".join(notes)
    return values


def metadata_after(report: SourceChangeRow) -> dict[str, str]:
    """Return catalog fields the source check found changed."""
    metadata = report.metadata if isinstance(report.metadata, dict) else {}
    after = metadata.get("after")
    if not isinstance(after, dict):
        return {}
    return {
        key: str(value)
        for key, value in after.items()
        if key in _METADATA_COLUMNS
    }


def refreshed_inventory(
    record: dict[str, Any],
    report: SourceChangeRow,
    folder: Path,
) -> tuple[int, str]:
    """
    Return file count and formatted size after this refresh.

    Args:
        record: Projects row, with the published ``num_files`` and ``file_size``.
        report: Source-check report.
        folder: Refresh folder, used for reprinted page PDF sizes.
    """
    pdf_count, pdf_bytes = _sidecar_totals(folder)
    count = _as_int(record.get("num_files"))
    count += len(report.added) + len(report.changed) + pdf_count + 2
    size = parse_file_size_to_bytes(record.get("file_size")) or 0
    size += _added_bytes(report) + _changed_bytes(report, folder) + pdf_bytes
    size += len(report.report_text.encode("utf-8-sig"))
    return count, format_file_size(max(size, 0))


def _added_bytes(report: SourceChangeRow) -> int:
    """Sum known sizes of files the catalog added."""
    return _item_bytes(report.added, None)


def _changed_bytes(report: SourceChangeRow, folder: Path) -> int:
    """Sum the new sizes of files whose old copies stay on DataLumos."""
    return _item_bytes(report.changed, folder)


def _item_bytes(items: list[dict[str, Any]], folder: Path | None) -> int:
    """Sum catalog sizes, falling back to the downloaded file when needed."""
    total = 0
    for item in items:
        size = item.get("size_bytes")
        if isinstance(size, int):
            total += size
            continue
        if folder is None:
            continue
        path = folder / str(item.get("relative_path") or "")
        if path.is_file():
            total += path.stat().st_size
    return total


def _sidecar_totals(folder: Path) -> tuple[int, int]:
    """Return count and bytes of reprinted page files in the refresh folder."""
    if not folder.is_dir():
        return 0, 0
    count = 0
    total = 0
    for path in folder.iterdir():
        if path.is_file() and path.name != HISTORY_NAME and is_generated_sidecar(path):
            count += 1
            total += path.stat().st_size
    return count, total


def _as_int(value: object) -> int:
    """Return ``value`` as an int, or 0 when it is missing."""
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
