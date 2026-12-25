"""Tests for the refresh collect-date stamp and folder name."""

from __future__ import annotations

import unittest

from utils.refresh_history import stamp_latest_history_date, update_history_folder_name


class TestRefreshHistory(unittest.TestCase):
    """The latest history section and the folder name use the collect date."""

    def test_folder_name_uses_the_compact_collect_date(self) -> None:
        """The DataLumos folder is YYYYMMDD_UpdateHistory."""
        self.assertEqual(
            update_history_folder_name("2026-12-24"),
            "20261224_UpdateHistory",
        )

    def test_only_the_latest_section_date_changes(self) -> None:
        """An earlier Changes in section keeps its own date."""
        text = (
            "Changes in V2 2026-01-01\n\n"
            "Changed:\n  f2.txt\n\n"
            "Changes in V3 2026-02-01\n\n"
            "Added:\n  f5.txt\n"
        )
        stamped = stamp_latest_history_date(text, "2026-12-24")
        self.assertIn("Changes in V2 2026-01-01", stamped)
        self.assertIn("Changes in V3 2026-12-24", stamped)
        self.assertNotIn("Changes in V3 2026-02-01", stamped)


if __name__ == "__main__":
    unittest.main()
