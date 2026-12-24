"""Tests for the database fields a refresh collect writes."""

from __future__ import annotations

import unittest

from collectors.RefreshRecord import metadata_after, refreshed_inventory
from storage.SourceChangeStore import SourceChangeRow


def _report(**kwargs: object) -> SourceChangeRow:
    """Build a source-check report."""
    values: dict[str, object] = {
        "drpid": 12,
        "page_gone": False,
        "unavailable_reason": "",
        "metadata": {},
        "added": [],
        "changed": [],
        "deleted": [],
        "report_text": "Changes in V2 2026-12-08\n",
        "checked_at": "2026-12-08 11:00:00",
    }
    values.update(kwargs)
    return SourceChangeRow(**values)  # type: ignore[arg-type]


class TestRefreshRecord(unittest.TestCase):
    """Refresh stores the new catalog fields and the adjusted inventory."""

    def test_metadata_after_keeps_storage_columns(self) -> None:
        """Only changed catalog fields that the projects table stores are copied."""
        report = _report(
            metadata={
                "before": {"title": "Old"},
                "after": {"title": "New title", "ignored": "no"},
            }
        )
        self.assertEqual(metadata_after(report), {"title": "New title"})

    def test_changed_lengths_and_history_update_the_inventory(self) -> None:
        """A first refresh adds Update History and applies length changes."""
        report = _report(
            changed=[
                {
                    "relative_path": "data.zip",
                    "source_url": "https://example.com/data.zip",
                    "size_bytes": 3000,
                }
            ],
            report_text=(
                "Changes in V2 2026-12-08\n\n"
                "Changed:\n"
                "  data.zip\n"
                "    length changed from 1000 to 3000\n"
            ),
        )
        count, size = refreshed_inventory(
            {
                "num_files": 5,
                "file_size": "10000 B",
                "published_url": "https://www.datalumos.org/datalumos/project/1/version/V1/view",
            },
            report,
        )
        self.assertEqual(count, 6)
        self.assertEqual(size, "11.8 KB")

    def test_deleted_files_stay_in_the_count(self) -> None:
        """A file dropped by the catalog stays counted because DataLumos keeps it."""
        report = _report(deleted=["old.zip"])
        count, _size = refreshed_inventory(
            {
                "num_files": 4,
                "file_size": "10 B",
                "published_url": "https://example.com/version/V2/view",
            },
            report,
        )
        self.assertEqual(count, 4)
