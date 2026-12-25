"""Tests for refresh republish project selection."""

from __future__ import annotations

import unittest

from orchestration.refresh_republish_select import (
    first_publish_projects,
    refresh_uploaded_projects,
)


class TestRefreshRepublishSelect(unittest.TestCase):
    """Uploaded refresh rows are separated from a first publish."""

    def test_refresh_uploaded_keeps_dated_rows(self) -> None:
        """Only rows with refresh_collect_date are refresh republish candidates."""
        rows = [
            {"DRPID": 1, "refresh_collect_date": "2026-12-24"},
            {"DRPID": 2, "refresh_collect_date": None},
            {"DRPID": 3},
        ]
        kept = refresh_uploaded_projects(rows)
        self.assertEqual([row["DRPID"] for row in kept], [1])

    def test_first_publish_drops_refresh_rows(self) -> None:
        """Publish skips uploaded rows that finished a refresh collect."""
        rows = [
            {"DRPID": 1, "refresh_collect_date": "2026-12-24"},
            {"DRPID": 2, "refresh_collect_date": ""},
        ]
        kept = first_publish_projects(rows)
        self.assertEqual([row["DRPID"] for row in kept], [2])
