"""
Database fields written when ``collect --refresh`` finishes.

The new catalog metadata replaces the stored values so upload can post them.
File count and size are adjusted for added files, changed lengths, and the
Update History file. Files the catalog dropped stay counted, because they
are left on DataLumos.
"""

from __future__ import annotations

import re
from typing import Any

from storage.SourceChangeStore import SourceChangeRow
from utils.file_utils import format_file_size, parse_file_size_to_bytes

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
_VERSION_RE = re.compile(r"/version/V(\d+)", re.IGNORECASE)
_LENGTH_RE = re.compile(r"length changed from (\d+) to (\d+)")


def refresh_record_values(
    record: dict[str, Any],
    report: SourceChangeRow,
    folder: str,
    status: str,
    notes: list[str],
) -> dict[str, Any]:
    """
    Return the projects-row update for a finished refresh collect.

    Args:
        record: Projects row before the refresh.
        report: Source-check report the refresh collected.
        folder: Recreated project folder.
        status: Refresh collected status.
        notes: Download notes, stored when any file was deferred.
    """
    values: dict[str, Any] = {
        "status": status,
        "folder_path": folder,
        "errors": None,
    }
    values.update(metadata_after(report))
    count, size = refreshed_inventory(record, report)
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
) -> tuple[int, str]:
    """
    Return file count and formatted size after this refresh.

    Args:
        record: Projects row, with the published ``num_files`` and ``file_size``.
        report: Source-check report.
    """
    count = _as_int(record.get("num_files")) + len(report.added)
    size = parse_file_size_to_bytes(record.get("file_size")) or 0
    size += _added_bytes(report)
    size += _changed_delta(report)
    if history_file_is_new(str(record.get("published_url") or "")):
        count += 1
        size += len(report.report_text.encode("utf-8-sig"))
    return count, format_file_size(max(size, 0))


def history_file_is_new(published_url: str) -> bool:
    """Return True when Update History.txt has not been uploaded yet."""
    match = _VERSION_RE.search(published_url or "")
    if match is None:
        return True
    return int(match.group(1)) <= 1


def _added_bytes(report: SourceChangeRow) -> int:
    """Sum known sizes of files the catalog added."""
    total = 0
    for item in report.added:
        size = item.get("size_bytes")
        if isinstance(size, int):
            total += size
    return total


def _changed_delta(report: SourceChangeRow) -> int:
    """Return the byte change of files whose length changed."""
    priors = _prior_lengths(report.report_text)
    delta = 0
    for item in report.changed:
        name = str(item.get("relative_path") or "")
        new_size = item.get("size_bytes")
        old_size = priors.get(name)
        if isinstance(new_size, int) and old_size is not None:
            delta += new_size - old_size
    return delta


def _prior_lengths(report_text: str) -> dict[str, int]:
    """Read ``length changed from A to B`` lines, keyed by file name."""
    priors: dict[str, int] = {}
    current = ""
    for line in report_text.splitlines():
        stripped = line.strip()
        if line.startswith("  ") and not line.startswith("    ") and stripped:
            current = stripped
            continue
        match = _LENGTH_RE.search(stripped)
        if current and match:
            priors[current] = int(match.group(1))
    return priors


def _as_int(value: object) -> int:
    """Return ``value`` as an int, or 0 when it is missing."""
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
