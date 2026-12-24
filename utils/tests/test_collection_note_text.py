"""Tests for collection-notes text posted to DataLumos."""

from __future__ import annotations

import unittest

from utils.collection_note_text import collection_note_text, refresh_updated_date


class TestCollectionNoteText(unittest.TestCase):
    """Download and update dates are appended only when present."""

    def test_refresh_notes_include_both_dates(self) -> None:
        """A refresh keeps the download date and adds the update date."""
        text = collection_note_text(
            "Collected by the office.",
            "2026-01-02",
            "2026-12-08",
        )
        self.assertEqual(
            text,
            "Collected by the office. (Downloaded 2026-01-02) (Updated 2026-12-08)",
        )

    def test_first_upload_omits_the_update_date(self) -> None:
        """A first upload stamps only the download date."""
        text = collection_note_text("Collected by the office.", "2026-01-02")
        self.assertEqual(text, "Collected by the office. (Downloaded 2026-01-02)")

    def test_refresh_updated_date_uses_the_source_check(self) -> None:
        """A refresh status takes the date from last_source_check."""
        self.assertEqual(
            refresh_updated_date(
                {
                    "status": "collected - large - refresh",
                    "last_source_check": "2026-12-08 11:00:00",
                }
            ),
            "2026-12-08",
        )

    def test_first_collect_has_no_update_date(self) -> None:
        """A first-collect status does not stamp an update date."""
        self.assertEqual(
            refresh_updated_date(
                {
                    "status": "collected",
                    "last_source_check": "2026-12-08 11:00:00",
                }
            ),
            "",
        )


if __name__ == "__main__":
    unittest.main()
