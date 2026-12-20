"""Tests for date_updated_for."""

from __future__ import annotations

import sqlite3
import unittest
from unittest.mock import patch

from publisher.date_updated import date_updated_for
from storage.SourceChangeStore import SourceChangeRow, SourceChangeStore
from utils.Logger import Logger


def _row(drpid: int, checked_at: str, *, page_gone: bool = False) -> SourceChangeRow:
    """Build a stored source-change row."""
    return SourceChangeRow(
        drpid=drpid,
        page_gone=page_gone,
        unavailable_reason="",
        metadata={},
        added=[],
        changed=[],
        deleted=[],
        report_text="Changes in V2",
        checked_at=checked_at,
    )


class TestDateUpdatedFor(unittest.TestCase):
    """Tests for date_updated_for."""

    def setUp(self) -> None:
        """Create an in-memory source_changes table."""
        Logger.initialize(log_level="ERROR", log_file=False)
        self.connection = sqlite3.connect(":memory:")
        SourceChangeStore.ensure_schema(self.connection)
        self.store = SourceChangeStore(self.connection)
        patcher = patch(
            "publisher.date_updated.sqlite_connection", return_value=self.connection
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.connection.close)

    def test_returns_checked_date(self) -> None:
        """The date part of checked_at is returned."""
        self.store.replace(_row(7, "2026-12-20 16:05:11"))
        self.assertEqual(date_updated_for({"DRPID": 7}), "2026-12-20")

    def test_blank_without_row_or_drpid(self) -> None:
        """No stored change, or no DRPID, gives an empty value."""
        self.assertEqual(date_updated_for({"DRPID": 8}), "")
        self.assertEqual(date_updated_for({}), "")

    def test_missing_page_is_not_an_update(self) -> None:
        """A page_gone report does not count as an update."""
        self.store.replace(_row(9, "2026-12-20 10:00:00", page_gone=True))
        self.assertEqual(date_updated_for({"DRPID": 9}), "")

    def test_database_error_gives_blank(self) -> None:
        """A missing table is treated as no update."""
        self.connection.execute("DROP TABLE source_changes")
        self.assertEqual(date_updated_for({"DRPID": 7}), "")


if __name__ == "__main__":
    unittest.main()
