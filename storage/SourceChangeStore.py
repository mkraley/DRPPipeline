"""
One stored source-check report per project.

The report survives the folder wipe that collect performs.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS source_changes (
    drpid INTEGER PRIMARY KEY,
    page_gone INTEGER NOT NULL DEFAULT 0,
    unavailable_reason TEXT,
    metadata_json TEXT NOT NULL,
    added_json TEXT NOT NULL,
    changed_json TEXT NOT NULL,
    deleted_json TEXT NOT NULL,
    report_text TEXT NOT NULL,
    checked_at TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class SourceChangeRow:
    """The last source-check report for one DRPID."""

    drpid: int
    page_gone: bool
    unavailable_reason: str
    metadata: dict[str, Any]
    added: list[dict[str, Any]]
    changed: list[dict[str, Any]]
    deleted: list[str]
    report_text: str
    checked_at: str


class SourceChangeStore:
    """Read and replace ``source_changes`` rows."""

    @staticmethod
    def ensure_schema(connection: sqlite3.Connection) -> None:
        """Create ``source_changes`` when it is missing."""
        connection.executescript(_SCHEMA_SQL)
        connection.commit()

    def __init__(self, connection: sqlite3.Connection) -> None:
        """
        Bind the store to an open SQLite connection.

        Args:
            connection: Connection opened by ``StorageSQLLite``.
        """
        self._connection = connection

    def replace(self, row: SourceChangeRow) -> None:
        """Insert or replace the report for one DRPID."""
        self._connection.execute(
            """
            INSERT INTO source_changes (
                drpid, page_gone, unavailable_reason, metadata_json,
                added_json, changed_json, deleted_json, report_text, checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(drpid) DO UPDATE SET
                page_gone = excluded.page_gone,
                unavailable_reason = excluded.unavailable_reason,
                metadata_json = excluded.metadata_json,
                added_json = excluded.added_json,
                changed_json = excluded.changed_json,
                deleted_json = excluded.deleted_json,
                report_text = excluded.report_text,
                checked_at = excluded.checked_at
            """,
            (
                int(row.drpid),
                1 if row.page_gone else 0,
                row.unavailable_reason,
                json.dumps(row.metadata),
                json.dumps(row.added),
                json.dumps(row.changed),
                json.dumps(row.deleted),
                row.report_text,
                row.checked_at,
            ),
        )
        self._connection.commit()

    def delete(self, drpid: int) -> None:
        """Remove the report for one DRPID when a later check finds no changes."""
        self._connection.execute(
            "DELETE FROM source_changes WHERE drpid = ?",
            (int(drpid),),
        )
        self._connection.commit()

    def get(self, drpid: int) -> SourceChangeRow | None:
        """Return the stored report, or None when this project has not been checked."""
        cursor = self._connection.execute(
            """
            SELECT drpid, page_gone, unavailable_reason, metadata_json,
                   added_json, changed_json, deleted_json, report_text, checked_at
            FROM source_changes WHERE drpid = ?
            """,
            (int(drpid),),
        )
        found = cursor.fetchone()
        if found is None:
            return None
        return _row_from_sql(found)


def _row_from_sql(found: tuple[Any, ...]) -> SourceChangeRow:
    """Build a report row from one SELECT tuple."""
    return SourceChangeRow(
        drpid=int(found[0]),
        page_gone=bool(found[1]),
        unavailable_reason=str(found[2] or ""),
        metadata=_json_object(found[3]),
        added=_json_list(found[4]),
        changed=_json_list(found[5]),
        deleted=[str(item) for item in _json_list(found[6])],
        report_text=str(found[7] or ""),
        checked_at=str(found[8] or ""),
    )


def _json_object(raw: str) -> dict[str, Any]:
    """Parse a JSON object, or return an empty dict."""
    loaded = json.loads(raw or "{}")
    if isinstance(loaded, dict):
        return loaded
    return {}


def _json_list(raw: str) -> list[Any]:
    """Parse a JSON array, or return an empty list."""
    loaded = json.loads(raw or "[]")
    if isinstance(loaded, list):
        return loaded
    return []
