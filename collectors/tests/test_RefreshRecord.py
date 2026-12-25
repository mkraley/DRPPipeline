"""Tests for the database fields a refresh collect writes."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from collectors.RefreshRecord import metadata_after, refresh_record_values, refreshed_inventory
from storage.SourceChangeStore import SourceChangeRow
from utils.file_utils import format_file_size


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
        "report_text": "Changes in V2 2026-12-24\n",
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

    def test_changed_file_keeps_the_old_copy_in_the_inventory(self) -> None:
        """A changed file adds the new bytes and keeps the archived copy counted."""
        report = _report(
            changed=[
                {
                    "relative_path": "data.zip",
                    "source_url": "https://example.com/data.zip",
                    "size_bytes": 3000,
                }
            ],
            report_text="Changes in V2 2026-12-24\n",
        )
        with tempfile.TemporaryDirectory() as tmp:
            count, size = refreshed_inventory(
                {"num_files": 5, "file_size": "10000 B"},
                report,
                Path(tmp),
            )
        history = len(report.report_text.encode("utf-8-sig"))
        self.assertEqual(count, 8)
        self.assertEqual(size, format_file_size(10000 + 3000 + history))

    def test_reprinted_pdf_and_folder_are_counted(self) -> None:
        """A reprinted page PDF is archived, and the dated folder is counted."""
        report = _report()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "catalog_page.pdf").write_bytes(b"pdf-bytes")
            count, size = refreshed_inventory(
                {"num_files": 3, "file_size": "100 B"},
                report,
                folder,
            )
        history = len(report.report_text.encode("utf-8-sig"))
        self.assertEqual(count, 6)
        self.assertEqual(size, f"{100 + 9 + history} B")

    def test_deleted_files_stay_in_the_count(self) -> None:
        """A file dropped by the catalog stays counted because DataLumos keeps it."""
        report = _report(deleted=["old.zip"])
        with tempfile.TemporaryDirectory() as tmp:
            count, _size = refreshed_inventory(
                {"num_files": 4, "file_size": "10 B"},
                report,
                Path(tmp),
            )
        self.assertEqual(count, 6)

    def test_refresh_record_stores_the_collect_date(self) -> None:
        """The projects row keeps the collect date used for the update folder."""
        values = refresh_record_values(
            {"num_files": 1, "file_size": "10 B"},
            _report(),
            r"C:\DataRescue\EPA\EPA000001",
            "collected - refresh",
            [],
            "2026-12-24",
        )
        self.assertEqual(values["refresh_collect_date"], "2026-12-24")
