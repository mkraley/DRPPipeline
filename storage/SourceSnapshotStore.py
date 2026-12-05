"""
Catalog file list accepted by the last successful source check.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS source_snapshot (
    drpid INTEGER NOT NULL,
    relative_path TEXT NOT NULL,
    source_url TEXT,
    size_bytes INTEGER,
    checksum TEXT,
    last_modified TEXT,
    PRIMARY KEY (drpid, relative_path)
);
CREATE INDEX IF NOT EXISTS idx_source_snapshot_drpid ON source_snapshot(drpid);
"""


@dataclass(frozen=True)
class SnapshotFile:
    """One catalog file remembered for the next source check."""

    relative_path: str
    source_url: str
    size_bytes: int | None
    checksum: str | None = None
    last_modified: str | None = None


class SourceSnapshotStore:
    """Replace and read ``source_snapshot`` rows for one project."""

    @staticmethod
    def ensure_schema(connection: sqlite3.Connection) -> None:
        """Create ``source_snapshot`` when it is missing."""
        connection.executescript(_SCHEMA_SQL)
        connection.commit()

    def __init__(self, connection: sqlite3.Connection) -> None:
        """
        Bind the store to an open SQLite connection.

        Args:
            connection: Connection opened by ``StorageSQLLite``.
        """
        self._connection = connection

    def replace(self, drpid: int, files: list[SnapshotFile]) -> None:
        """Replace the catalog file list stored for ``drpid``."""
        self._connection.execute(
            "DELETE FROM source_snapshot WHERE drpid = ?",
            (int(drpid),),
        )
        self._connection.executemany(
            """
            INSERT INTO source_snapshot (
                drpid, relative_path, source_url, size_bytes, checksum, last_modified
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    int(drpid),
                    item.relative_path,
                    item.source_url,
                    item.size_bytes,
                    item.checksum,
                    item.last_modified,
                )
                for item in files
            ],
        )
        self._connection.commit()

    def list_for_project(self, drpid: int) -> list[SnapshotFile]:
        """Return the stored catalog files in path order."""
        cursor = self._connection.execute(
            """
            SELECT relative_path, source_url, size_bytes, checksum, last_modified
            FROM source_snapshot WHERE drpid = ? ORDER BY relative_path
            """,
            (int(drpid),),
        )
        return [
            SnapshotFile(
                relative_path=str(row[0]),
                source_url=str(row[1] or ""),
                size_bytes=None if row[2] is None else int(row[2]),
                checksum=None if row[3] is None else str(row[3]),
                last_modified=None if row[4] is None else str(row[4]),
            )
            for row in cursor.fetchall()
        ]
