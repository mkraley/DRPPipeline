"""Tests for the source-check age window."""

import unittest
from datetime import datetime

from check_source.RecheckWindow import due_projects
from utils.Args import Args


class TestRecheckWindow(unittest.TestCase):
    """Projects are due when their last check is old or missing."""

    def setUp(self) -> None:
        """Initialize Args so the window can be overridden."""
        import sys

        self._argv = sys.argv.copy()
        sys.argv = ["test", "noop"]
        Args.initialize()

    def tearDown(self) -> None:
        """Restore argv."""
        import sys

        sys.argv = self._argv

    def test_missing_check_is_due(self) -> None:
        """A project that has never been checked is due."""
        rows = due_projects([{"DRPID": 1, "last_source_check": None}])
        self.assertEqual(len(rows), 1)

    def test_recent_check_is_skipped(self) -> None:
        """A check inside the window is not due."""
        Args._config["recheck_after_days"] = 30
        rows = due_projects(
            [{"DRPID": 1, "last_source_check": "2026-12-01 10:00:00"}],
            now=datetime(2026, 12, 5, 12, 0, 0),
        )
        self.assertEqual(rows, [])

    def test_zero_days_checks_every_row(self) -> None:
        """Zero disables the window."""
        Args._config["recheck_after_days"] = 0
        rows = due_projects(
            [{"DRPID": 1, "last_source_check": "2026-12-05 10:00:00"}],
            now=datetime(2026, 12, 5, 12, 0, 0),
        )
        self.assertEqual(len(rows), 1)
