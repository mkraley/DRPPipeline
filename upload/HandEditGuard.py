"""
Keep text that was edited by hand on DataLumos during a refresh upload.

A refresh posts to a project that is already public. Before a text field is
written, its current DataLumos value is compared with what the pipeline last
published. A difference means someone edited it on DataLumos, so the field is
left alone and the upload warns when the catalog also changed it.

Summary, original URL, and notes come back from DataLumos exactly as posted.
Keywords do not (DataLumos drops duplicates), so they are compared as a set.

Example:
    baseline = refresh_baseline(project)
    kept = hand_edited_fields(matched, metadata_from_project(baseline))
"""

from __future__ import annotations

from typing import Any

from upload.DepositAttribute import DepositAttribute, tilde_join
from upload.DepositMetadata import DepositMetadata

GUARDED_FIELDS = ("summary", "original_url", "notes", "keywords")
_REFRESH_SUFFIX = "- refresh"


def is_refresh_upload(project: dict[str, Any]) -> bool:
    """Return True for a ``collect --refresh`` row (``collected … - refresh``)."""
    return str(project.get("status") or "").strip().endswith(_REFRESH_SUFFIX)


def refresh_baseline(project: dict[str, Any]) -> dict[str, Any] | None:
    """
    Return the project as last published, or None when this is not a refresh.

    Fields the source check changed are put back to their earlier values.

    Args:
        project: Projects row being uploaded.
    """
    if not is_refresh_upload(project):
        return None
    before = _metadata_before(int(project.get("DRPID") or 0))
    return {**project, **before}


def hand_edited_fields(
    matched: dict[str, DepositAttribute],
    published: DepositMetadata,
) -> set[str]:
    """
    Return guarded fields whose DataLumos value differs from what was published.

    Args:
        matched: Deposit attributes by field name, with current values.
        published: Metadata the pipeline posted when it last uploaded.
    """
    edited: set[str] = set()
    for field in GUARDED_FIELDS:
        attr = matched.get(field)
        if attr is None:
            continue
        stored = "" if attr.value is None else str(attr.value)
        if not _same(field, stored, published_value(published, field)):
            edited.add(field)
    return edited


def published_value(metadata: DepositMetadata, field: str) -> str:
    """Return the wire value posted for one guarded field."""
    if field == "keywords":
        return tilde_join(list(metadata.keywords))
    return str(getattr(metadata, field))


def _same(field: str, stored: str, published: str) -> bool:
    """Compare one field the way DataLumos stores it."""
    if field == "keywords":
        return _terms(stored) == _terms(published)
    return stored == published


def _terms(value: str) -> set[str]:
    """Split a ``~~``-joined keyword value into case-folded terms."""
    return {term.strip().casefold() for term in value.split("~~") if term.strip()}


def _metadata_before(drpid: int) -> dict[str, Any]:
    """Return the pre-change metadata stored by the last source check."""
    from check_source.SourceCheckPersist import sqlite_connection
    from storage.SourceChangeStore import SourceChangeStore

    row = SourceChangeStore(sqlite_connection()).get(drpid)
    if row is None:
        return {}
    before = row.metadata.get("before") if isinstance(row.metadata, dict) else None
    return dict(before) if isinstance(before, dict) else {}
