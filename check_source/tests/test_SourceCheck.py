"""Tests for the generic check_source module."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from check_source.ChangeReport import CatalogFile, ChangeReport
from check_source.SourceCheck import SourceCheck
from check_source.SourceCheckPersist import outcome_message
from check_source.SourceCheckFactory import (
    SourceComparerNotImplemented,
    create_comparer,
)
from storage import Storage
from storage.SourceChangeStore import SourceChangeStore
from storage.SourceSnapshotStore import SourceSnapshotStore
from utils.Args import Args
from utils.Logger import Logger


class _Comparer:
    """Comparer double that returns a fixed report."""

    def __init__(self, report: ChangeReport) -> None:
        self._report = report
        self.calls = 0

    def compare(self, record: dict, published: dict, snapshot: list) -> ChangeReport:
        self.calls += 1
        self.published = published
        return self._report


class TestSourceCheck(unittest.TestCase):
    """SourceCheck stores the report and sets status."""

    def setUp(self) -> None:
        """Create a temp database and output folder."""
        import sys

        self._argv = sys.argv.copy()
        sys.argv = ["test", "noop"]
        Args.initialize()
        Logger.initialize(log_level="WARNING")
        self.temp = Path(tempfile.mkdtemp())
        Args._config["base_output_dir"] = str(self.temp)
        Args._config["google_sheet_name"] = "USFS"
        Storage.reset()
        Storage.initialize("StorageSQLLite", db_path=self.temp / "check.db")
        self.drpid = Storage.create_record("https://example.com/catalog")
        Storage.update_record(
            self.drpid,
            {
                "status": "updated_inventory",
                "title": "Old",
                "published_url": "https://www.datalumos.org/datalumos/project/1/version/V1/view",
                "download_date": "2026-05-26",
            },
        )

    def tearDown(self) -> None:
        """Close the database and remove the temp folder."""
        import shutil
        import sys

        Storage.reset()
        sys.argv = self._argv
        shutil.rmtree(self.temp, ignore_errors=True)

    def test_change_writes_report_and_status(self) -> None:
        """A metadata change becomes source_changed and a report file."""
        report = ChangeReport(
            metadata_before={"title": "Old"},
            metadata_after={"title": "New"},
            catalog_files=[CatalogFile("data.zip", "https://example.com/data.zip", 10)],
        )
        SourceCheck(_Comparer(report), published_reader=lambda _record: {}).run(self.drpid)
        stored = Storage.get(self.drpid)
        assert stored is not None
        self.assertEqual(stored["status"], "source_changed")
        self.assertIn("last_source_check", stored)
        folder = Path(stored["folder_path"])
        text = (folder / "Update History.txt").read_text(encoding="utf-8-sig")
        self.assertRegex(text, r"Changes in V2 \d{4}-\d{2}-\d{2}")
        self.assertIn("Old", text)
        self.assertIn("New", text)
        saved = SourceChangeStore(_connection()).get(self.drpid)
        assert saved is not None
        self.assertEqual(saved.metadata["before"]["title"], "Old")
        snapshot = SourceSnapshotStore(_connection()).list_for_project(self.drpid)
        self.assertEqual(snapshot[0].relative_path, "data.zip")

    def test_no_changes_skips_report_and_folder(self) -> None:
        """An unchanged project updates the check time and snapshot only."""
        report = ChangeReport(
            catalog_files=[CatalogFile("data.zip", "https://example.com/data.zip", 10)],
        )
        SourceCheck(_Comparer(report), published_reader=lambda _record: {}).run(self.drpid)
        stored = Storage.get(self.drpid)
        assert stored is not None
        self.assertEqual(stored["status"], "updated_inventory")
        self.assertIn("last_source_check", stored)
        self.assertNotIn("folder_path", stored)
        self.assertIsNone(SourceChangeStore(_connection()).get(self.drpid))
        snapshot = SourceSnapshotStore(_connection()).list_for_project(self.drpid)
        self.assertEqual(snapshot[0].relative_path, "data.zip")
        folders = [path for path in self.temp.iterdir() if path.is_dir()]
        self.assertEqual(folders, [])

    def test_second_change_appends_the_next_version(self) -> None:
        """Each check that finds a difference adds a header for the next version."""
        first = ChangeReport(
            added=[CatalogFile("a.csv", "https://example.com/a.csv", 1)],
            catalog_files=[CatalogFile("a.csv", "https://example.com/a.csv", 1)],
        )
        second = ChangeReport(
            deleted=["a.csv"],
            changed=[CatalogFile("b.csv", "https://example.com/b.csv", 2)],
            catalog_files=[CatalogFile("b.csv", "https://example.com/b.csv", 2)],
        )
        SourceCheck(_Comparer(first), published_reader=lambda _record: {}).run(self.drpid)
        SourceCheck(_Comparer(second), published_reader=lambda _record: {}).run(self.drpid)
        stored = Storage.get(self.drpid)
        assert stored is not None
        text = (Path(stored["folder_path"]) / "Update History.txt").read_text(encoding="utf-8-sig")
        self.assertLess(text.index("Changes in V2"), text.index("Changes in V3"))
        self.assertIn("Added:\n  a.csv", text)
        self.assertLess(text.index("Deleted:\n  a.csv"), text.index("Changed:\n  b.csv"))

    def test_later_clean_check_keeps_update_history(self) -> None:
        """A later check with no differences does not append or erase the history."""
        changed = ChangeReport(
            added=[CatalogFile("a.csv", "https://example.com/a.csv", 1)],
            catalog_files=[CatalogFile("a.csv", "https://example.com/a.csv", 1)],
        )
        SourceCheck(_Comparer(changed), published_reader=lambda _record: {}).run(self.drpid)
        clean = ChangeReport(
            catalog_files=[CatalogFile("a.csv", "https://example.com/a.csv", 1)],
        )
        SourceCheck(_Comparer(clean), published_reader=lambda _record: {}).run(self.drpid)
        saved = SourceChangeStore(_connection()).get(self.drpid)
        assert saved is not None
        self.assertEqual(saved.report_text.count("Changes in V"), 1)
        stored = Storage.get(self.drpid)
        assert stored is not None
        self.assertEqual(stored["status"], "updated_inventory")

    def test_page_gone_does_not_replace_snapshot(self) -> None:
        """A missing catalog page sets source_unavailable and keeps no file list."""
        SourceCheck(
            _Comparer(ChangeReport(page_gone=True, unavailable_reason="HTTP 404")),
            published_reader=lambda _record: {"data.zip": 10},
        ).run(self.drpid)
        stored = Storage.get(self.drpid)
        assert stored is not None
        self.assertEqual(stored["status"], "source_unavailable")
        self.assertEqual(SourceSnapshotStore(_connection()).list_for_project(self.drpid), [])

    def test_unknown_source_does_not_change_the_row(self) -> None:
        """A source without a comparer is logged and left at updated_inventory."""
        with self.assertRaises(SourceComparerNotImplemented):
            create_comparer("aqs")
        SourceCheck().run(self.drpid)
        stored = Storage.get(self.drpid)
        assert stored is not None
        self.assertEqual(stored["status"], "updated_inventory")
        self.assertNotIn("last_source_check", stored)

    def test_close_closes_the_comparer(self) -> None:
        """The module close also closes a comparer that opened a browser."""
        comparer = _Comparer(ChangeReport())
        comparer.close = MagicMock()  # type: ignore[attr-defined]
        SourceCheck(comparer, published_reader=lambda _record: {}).close()
        comparer.close.assert_called_once()

    def test_outcome_message_names_a_clean_check(self) -> None:
        """A check with nothing different says so, instead of only the status."""
        self.assertEqual(outcome_message(ChangeReport()), "no differences found")
        self.assertEqual(
            outcome_message(ChangeReport(page_gone=True, unavailable_reason="HTTP 404")),
            "catalog page unavailable (HTTP 404)",
        )
        self.assertEqual(
            outcome_message(ChangeReport(metadata_before={"title": "Old"})),
            "differences found: metadata 1",
        )


def _connection():
    """Return the test database connection."""
    from storage.StorageSQLLite import StorageSQLLite

    instance = Storage._instance
    assert isinstance(instance, StorageSQLLite)
    return instance.sqlite_connection()
