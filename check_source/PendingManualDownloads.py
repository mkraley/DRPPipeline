"""
Leave files waiting for a manual download out of a source-check report.

A collector that skips a large file writes ``Skipped download (>1GB): NAME …``
into ``status_notes``. Until someone uploads that file to DataLumos it is a
known gap, not a source change. Once the file is on DataLumos it is compared
like any other file, so a later change to it is still reported.

Example:
    report = without_pending_manual_downloads(report, record["status_notes"], published)
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import PurePosixPath
from typing import Any

from check_source.ChangeReport import CatalogFile, ChangeReport
from collectors.SkipNoteFiles import parse_skip_note_publication_files


def pending_manual_names(status_notes: str | None, published_files: dict[str, Any]) -> set[str]:
    """
    Return skip-note file names that are not on DataLumos.

    Args:
        status_notes: Project ``status_notes``.
        published_files: DataLumos file name to size.
    """
    noted = {name for name, _url, _size in parse_skip_note_publication_files(status_notes)}
    return noted - set(published_files)


def without_pending_manual_downloads(
    report: ChangeReport,
    status_notes: str | None,
    published_files: dict[str, Any],
) -> ChangeReport:
    """
    Drop added and changed files that are still waiting for a manual download.

    Args:
        report: Report from ``diff_catalog``.
        status_notes: Project ``status_notes``.
        published_files: DataLumos file name to size.

    Returns:
        ``report`` unchanged when nothing is pending; otherwise a copy.
    """
    pending = pending_manual_names(status_notes, published_files)
    if not pending:
        return report
    return replace(
        report,
        added=_keep(report.added, pending),
        changed=_keep(report.changed, pending),
    )


def _keep(items: list[CatalogFile], pending: set[str]) -> list[CatalogFile]:
    """Return the files whose names are not pending a manual download."""
    return [item for item in items if PurePosixPath(item.relative_path).name not in pending]
