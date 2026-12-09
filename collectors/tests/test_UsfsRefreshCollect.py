"""Tests for USFS collect --refresh."""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from collectors.UsfsRefreshCollect import (
    UsfsRefreshCollect,
    _planned_file,
)
from storage.SourceChangeStore import SourceChangeRow
from utils.Args import Args
from utils.Logger import Logger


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


class TestUsfsRefreshCollect(unittest.TestCase):
    """Refresh reprints page PDFs and downloads only the reported files."""

    def setUp(self) -> None:
        self._argv = sys.argv.copy()
        sys.argv = ["test", "noop"]
        Args.initialize()
        Logger.initialize(log_level="WARNING")
        Args._config["refresh"] = True

    def tearDown(self) -> None:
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

    @patch("collectors.UsfsRefreshCollect.Storage")
    @patch("collectors.UsfsRefreshCollect.write_report_into")
    @patch("collectors.UsfsRefreshCollect.create_output_folder")
    @patch("collectors.UsfsRefreshCollect._load_report")
    def test_metadata_only_reprints_pdfs_and_downloads_nothing(
        self,
        load_report: MagicMock,
        create_folder: MagicMock,
        write_report: MagicMock,
        storage: MagicMock,
    ) -> None:
        """A metadata change reprints the three pages and does not download a zip."""
        folder = Path(r"C:\DataRescue\USFSData\USFS000012")
        create_folder.return_value = folder
        load_report.return_value = _report()
        collector = MagicMock()
        collector._page_downloader = MagicMock()
        collector._process_publication_files.return_value = ([], 0, set(), False)
        UsfsRefreshCollect(collector).collect(
            "https://www.fs.usda.gov/rds/archive/catalog/RDS-2026-0024",
            12,
            {"download_date": "2026-05-26", "datalumos_id": "248700", "published_url": "https://dl/V1"},
        )
        collector._save_page_pdfs.assert_called_once()
        downloaded = collector._process_publication_files.call_args.args[3]
        self.assertEqual(downloaded, [])
        write_report.assert_called_once_with(folder, "Changes in V2 2026-12-08\n")
        saved = storage.update_record.call_args.args[1]
        self.assertEqual(saved["status"], "collected - refresh")
        self.assertNotIn("download_date", saved)
        self.assertNotIn("datalumos_id", saved)
        self.assertNotIn("published_url", saved)

    @patch("collectors.UsfsRefreshCollect.Storage")
    @patch("collectors.UsfsRefreshCollect.write_report_into")
    @patch("collectors.UsfsRefreshCollect.create_output_folder")
    @patch("collectors.UsfsRefreshCollect._load_report")
    def test_downloads_only_added_and_changed_files(
        self,
        load_report: MagicMock,
        create_folder: MagicMock,
        write_report: MagicMock,
        storage: MagicMock,
    ) -> None:
        """Unchanged catalog files are not in the download list."""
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
        collector = MagicMock()
        collector._process_publication_files.return_value = ([], 0, {"zip"}, False)
        UsfsRefreshCollect(collector).collect(
            "https://www.fs.usda.gov/rds/archive/catalog/RDS-2026-0020",
            14,
            {},
        )
        downloaded = collector._process_publication_files.call_args.args[3]
        self.assertEqual(
            downloaded,
            [(
                "RDS-2026-0020.zip",
                "https://www.fs.usda.gov/rds/archive/products/RDS-2026-0020/RDS-2026-0020.zip",
                181724739,
            )],
        )
        write_report.assert_called_once()
        storage.update_record.assert_called_once()

    @patch("collectors.UsfsRefreshCollect.record_error")
    @patch("collectors.UsfsRefreshCollect.Storage")
    @patch("collectors.UsfsRefreshCollect.create_output_folder")
    @patch("collectors.UsfsRefreshCollect._load_report")
    def test_oversized_change_is_not_marked_collected(
        self,
        load_report: MagicMock,
        create_folder: MagicMock,
        storage: MagicMock,
        record_error: MagicMock,
    ) -> None:
        """A changed file over 1 GB stays out of the normal upload path."""
        create_folder.return_value = Path(r"C:\DataRescue\USFSData\USFS000017")
        load_report.return_value = _report(
            changed=[
                {
                    "relative_path": "big.zip",
                    "source_url": "https://example.com/big.zip",
                    "size_bytes": 30_000_000_000,
                }
            ]
        )
        collector = MagicMock()
        collector._process_publication_files.return_value = (
            ["Skipped download (>1GB): big.zip"],
            30_000_000_000,
            {"zip"},
            True,
        )
        UsfsRefreshCollect(collector).collect("https://www.fs.usda.gov/rds/archive/catalog/RDS-2026-0016", 17, {})
        record_error.assert_called_once()
        storage.update_record.assert_not_called()


class TestRefreshOnOtherSources(unittest.TestCase):
    """Sources other than USFS do not run a full collect when --refresh is set."""

    def test_base_collector_refuses_refresh(self) -> None:
        """A collector without a refresh path records an error and stops."""
        from collectors.CollectorBase import CollectorBase

        class _Stub(CollectorBase):
            """Collector used only to prove the refresh guard."""

            def _collect(self, url: str, drpid: int, record: dict[str, object]) -> dict[str, object]:
                raise AssertionError("full collect should not run")

        self._argv = sys.argv.copy()
        sys.argv = ["test", "noop"]
        Args.initialize()
        Args._config["refresh"] = True
        try:
            with patch("collectors.CollectorBase.Storage") as storage, patch(
                "collectors.CollectorBase.record_error"
            ) as record_error:
                storage.get.return_value = {"source_url": "https://example.com/data"}
                _Stub().run(3)
        finally:
            sys.argv = self._argv
        record_error.assert_called_once()
        self.assertIn("not implemented", record_error.call_args.args[1])
