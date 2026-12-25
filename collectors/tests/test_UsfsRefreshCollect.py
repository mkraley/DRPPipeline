"""Tests for collect --refresh, shared across sources."""

import sys
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from collectors.PlannedFile import PlannedFile
from collectors.RefreshCollect import RefreshCollect, _planned_file
from collectors.UsfsCollector import UsfsCollector
from storage.SourceChangeStore import SourceChangeRow
from utils.Args import Args
from utils.Logger import Logger
from utils.refresh_history import stamp_latest_history_date


def _report(**kwargs: object) -> SourceChangeRow:
    """Build a source-check report with the fields refresh reads."""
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


def _collector(notes: list[str], deferred: bool) -> MagicMock:
    """Return a collector whose refresh download hook is implemented."""
    collector = MagicMock()
    collector._supports_refresh_download = True
    collector.download_refresh_files.return_value = (notes, deferred)
    return collector


class TestRefreshCollect(unittest.TestCase):
    """Refresh downloads the reported subset and classifies its size."""

    def setUp(self) -> None:
        self._argv = sys.argv.copy()
        sys.argv = ["test", "noop"]
        Args.initialize()
        Logger.initialize(log_level="WARNING")
        Args._config["refresh"] = True
        self._date = patch(
            "collectors.RefreshCollect.refresh_collect_date",
            return_value="2026-12-24",
        )
        self._stamp = patch(
            "collectors.RefreshCollect._stamp_report",
            side_effect=_stamp_without_store,
        )
        self._date.start()
        self._stamp.start()

    def tearDown(self) -> None:
        self._stamp.stop()
        self._date.stop()
        sys.argv = self._argv

    def test_html_download_keeps_the_html_name(self) -> None:
        """An HTML catalog file is downloaded as HTML so the collector can print it."""
        planned = _planned_file(
            {
                "relative_path": "metadata.pdf",
                "source_url": "https://www.fs.usda.gov/rds/archive/products/RDS/_metadata_RDS.html",
                "size_bytes": None,
            }
        )
        self.assertEqual(planned.relative_path, "metadata_RDS.html")

    @patch("collectors.RefreshCollect.BudgetedDownload")
    @patch("collectors.RefreshCollect.Storage")
    @patch("collectors.RefreshCollect.write_report_into")
    @patch("collectors.RefreshCollect.create_output_folder")
    @patch("collectors.RefreshCollect._load_report")
    def test_metadata_only_reprints_pages_and_downloads_nothing(
        self,
        load_report: MagicMock,
        create_folder: MagicMock,
        write_report: MagicMock,
        storage: MagicMock,
        budget: MagicMock,
    ) -> None:
        """A metadata change reprints source pages and does not download a zip."""
        folder = Path(r"C:\DataRescue\USFSData\USFS000012")
        create_folder.return_value = folder
        load_report.return_value = _report()
        collector = _collector([], False)
        RefreshCollect(collector).collect(
            "https://www.fs.usda.gov/rds/archive/catalog/RDS-2026-0024",
            12,
            {"download_date": "2026-05-26", "datalumos_id": "248700", "published_url": "https://dl/V1"},
        )
        collector.reprint_refresh_pages.assert_called_once()
        downloaded = collector.download_refresh_files.call_args.args[2]
        self.assertEqual(downloaded, [])
        write_report.assert_called_once_with(folder, "Changes in V2 2026-12-24\n")
        saved = storage.update_record.call_args.args[1]
        self.assertEqual(saved["status"], "collected - refresh")
        self.assertEqual(saved["refresh_collect_date"], "2026-12-24")
        self.assertNotIn("download_date", saved)
        self.assertNotIn("datalumos_id", saved)
        self.assertNotIn("published_url", saved)
        self.assertIn("num_files", saved)
        self.assertIn("file_size", saved)
        budget.return_value.commit_inventory.assert_not_called()

    @patch("collectors.RefreshCollect.BudgetedDownload")
    @patch("collectors.RefreshCollect.Storage")
    @patch("collectors.RefreshCollect.write_report_into")
    @patch("collectors.RefreshCollect.create_output_folder")
    @patch("collectors.RefreshCollect._load_report")
    def test_downloads_only_added_and_changed_files(
        self,
        load_report: MagicMock,
        create_folder: MagicMock,
        write_report: MagicMock,
        storage: MagicMock,
        budget: MagicMock,
    ) -> None:
        """Unchanged catalog files are not in the download list."""
        del write_report, budget
        create_folder.return_value = Path(r"C:\DataRescue\USFSData\USFS000014")
        load_report.return_value = _report(
            changed=[
                {
                    "relative_path": "RDS-2026-0020.zip",
                    "source_url": "https://www.fs.usda.gov/rds/archive/products/RDS-2026-0020/RDS-2026-0020.zip",
                    "size_bytes": 181724739,
                }
            ]
        )
        collector = _collector([], False)
        RefreshCollect(collector).collect(
            "https://www.fs.usda.gov/rds/archive/catalog/RDS-2026-0020",
            14,
            {},
        )
        downloaded = collector.download_refresh_files.call_args.args[2]
        self.assertEqual(downloaded[0].relative_path, "RDS-2026-0020.zip")
        self.assertEqual(downloaded[0].size_bytes, 181724739)
        storage.update_record.assert_called_once()
        self.assertEqual(
            storage.update_record.call_args.args[1]["status"],
            "collected - refresh",
        )

    @patch("collectors.RefreshCollect.BudgetedDownload")
    @patch("collectors.RefreshCollect.Storage")
    @patch("collectors.RefreshCollect.write_report_into")
    @patch("collectors.RefreshCollect.create_output_folder")
    @patch("collectors.RefreshCollect._load_report")
    def test_large_change_uses_the_large_refresh_status(
        self,
        load_report: MagicMock,
        create_folder: MagicMock,
        write_report: MagicMock,
        storage: MagicMock,
        budget: MagicMock,
    ) -> None:
        """A changed set between 1 GiB and 25 GiB is collected - large - refresh."""
        del write_report
        create_folder.return_value = Path(r"C:\DataRescue\USFSData\USFS000014")
        load_report.return_value = _report(
            changed=[_file("mid.zip", 2 * 1024**3)]
        )
        collector = _collector(["Skipped download (>1GB): mid.zip"], True)
        RefreshCollect(collector).collect("https://example.com/catalog", 14, {})
        saved = storage.update_record.call_args.args[1]
        self.assertEqual(saved["status"], "collected - large - refresh")
        self.assertIn("Skipped download", saved["status_notes"])
        budget.return_value.commit_inventory.assert_called_once()

    @patch("collectors.RefreshCollect.BudgetedDownload")
    @patch("collectors.RefreshCollect.Storage")
    @patch("collectors.RefreshCollect.write_report_into")
    @patch("collectors.RefreshCollect.create_output_folder")
    @patch("collectors.RefreshCollect._load_report")
    def test_xlarge_change_uses_the_xlarge_refresh_status(
        self,
        load_report: MagicMock,
        create_folder: MagicMock,
        write_report: MagicMock,
        storage: MagicMock,
        budget: MagicMock,
    ) -> None:
        """A changed file of 25 GiB or more is collected - xlarge - refresh."""
        del write_report
        create_folder.return_value = Path(r"C:\DataRescue\USFSData\USFS000017")
        load_report.return_value = _report(
            changed=[_file("big.zip", 30_000_000_000)]
        )
        collector = _collector(["Skipped download (>1GB): big.zip"], True)
        RefreshCollect(collector).collect("https://example.com/catalog", 17, {})
        saved = storage.update_record.call_args.args[1]
        self.assertEqual(saved["status"], "collected - xlarge - refresh")
        budget.return_value.commit_inventory.assert_called_once()

    @patch("collectors.RefreshCollect.record_error")
    @patch("collectors.RefreshCollect.Storage")
    @patch("collectors.RefreshCollect.write_report_into")
    @patch("collectors.RefreshCollect.create_output_folder")
    @patch("collectors.RefreshCollect._load_report")
    def test_download_failure_does_not_mark_collected(
        self,
        load_report: MagicMock,
        create_folder: MagicMock,
        write_report: MagicMock,
        storage: MagicMock,
        record_error: MagicMock,
    ) -> None:
        """A failed download leaves the project on the source-check error status."""
        del write_report, record_error
        create_folder.return_value = Path(r"C:\DataRescue\USFSData\USFS000012")
        load_report.return_value = _report(changed=[_file("data.zip", 1000)])
        collector = _collector(["Download failed: data.zip"], False)
        RefreshCollect(collector).collect("https://example.com/catalog", 12, {})
        storage.update_record.assert_not_called()


def _stamp_without_store(
    drpid: int,
    report: SourceChangeRow,
    collect_date: str,
) -> SourceChangeRow:
    """Stamp the history date without writing SQLite."""
    del drpid
    return SourceChangeRow(
        drpid=report.drpid,
        page_gone=report.page_gone,
        unavailable_reason=report.unavailable_reason,
        metadata=report.metadata,
        added=report.added,
        changed=report.changed,
        deleted=report.deleted,
        report_text=stamp_latest_history_date(report.report_text, collect_date),
        checked_at=report.checked_at,
    )


def _file(name: str, size: int) -> dict[str, Any]:
    """Return one changed-file entry."""
    return {
        "relative_path": name,
        "source_url": f"https://example.com/{name}",
        "size_bytes": size,
    }


class TestUsfsRefreshHooks(unittest.TestCase):
    """USFS supplies the page reprint and the publication downloader."""

    def test_reprint_saves_the_three_page_pdfs(self) -> None:
        """The USFS hook prints the catalog, metadata, and file index."""
        collector = UsfsCollector.__new__(UsfsCollector)
        collector._page_downloader = MagicMock()
        collector._save_page_pdfs = MagicMock()
        folder = Path(r"C:\DataRescue\USFSData\USFS000012")
        collector.reprint_refresh_pages(
            12,
            folder,
            "https://www.fs.usda.gov/rds/archive/catalog/RDS-2026-0024",
        )
        collector._save_page_pdfs.assert_called_once()
        links = collector._save_page_pdfs.call_args.args[4]
        self.assertIn("RDS-2026-0024", links["metadata_url"])
        self.assertIn("RDS-2026-0024", links["fileindex_url"])

    def test_download_uses_the_publication_downloader(self) -> None:
        """The USFS hook passes the refresh files to the usual downloader."""
        collector = UsfsCollector.__new__(UsfsCollector)
        collector._page_downloader = MagicMock()
        collector._process_publication_files = MagicMock(return_value=([], 0, set(), False))
        planned = PlannedFile("RDS-2026-0020.zip", "https://example.com/a.zip", 100)
        notes, skipped = collector.download_refresh_files(14, Path("."), [planned])
        downloaded = collector._process_publication_files.call_args.args[3]
        self.assertEqual(downloaded, [("RDS-2026-0020.zip", "https://example.com/a.zip", 100)])
        self.assertEqual(notes, [])
        self.assertFalse(skipped)


class TestRefreshOnOtherSources(unittest.TestCase):
    """A source without a download hook does not run a full collect."""

    def test_base_collector_stops_without_a_download_hook(self) -> None:
        """The shared refresh path records an error and does not call _collect."""
        from collectors.CollectorBase import CollectorBase

        class _Stub(CollectorBase):
            """Collector used only to prove the refresh guard."""

            def _collect(self, url: str, drpid: int, record: dict[str, object]) -> dict[str, object]:
                raise AssertionError("full collect should not run")

        argv = sys.argv.copy()
        sys.argv = ["test", "noop"]
        Args.initialize()
        Args._config["refresh"] = True
        try:
            with patch("collectors.CollectorBase.Storage") as storage, patch(
                "collectors.RefreshCollect.record_error"
            ) as record_error:
                storage.get.return_value = {"source_url": "https://example.com/data"}
                _Stub().run(3)
        finally:
            sys.argv = argv
        record_error.assert_called_once()
        self.assertIn("not implemented", record_error.call_args.args[1])
