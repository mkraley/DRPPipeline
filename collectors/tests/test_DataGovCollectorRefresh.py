"""Tests for the Data.gov collector's ``collect --refresh`` hooks."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from collectors.DataGovFileDownloader import CATALOG_PDF_NAME
from collectors.PlannedFile import PlannedFile
from collectors.SsaCollector import SsaCollector
from utils.Logger import Logger

_URL = "https://catalog.data.gov/dataset/ssa-wait-times"


class TestDataGovCollectorRefresh(unittest.TestCase):
    """Refresh reprints the catalog PDF and downloads only the reported files."""

    def setUp(self) -> None:
        """Create a collector with a fake browser and a temp folder."""
        Logger.initialize(log_level="ERROR", log_file=False)
        self.folder = Path(tempfile.mkdtemp())
        self.collector = SsaCollector(headless=True)
        self.browser = MagicMock()
        self.collector._page_downloader = self.browser

    def tearDown(self) -> None:
        """Remove the temp folder."""
        shutil.rmtree(self.folder, ignore_errors=True)

    def test_supports_refresh(self) -> None:
        """Data.gov sources opt in to refresh downloads."""
        self.assertTrue(self.collector._supports_refresh_download)

    def test_reprint_warms_then_prints_the_catalog(self) -> None:
        """The warmup page opens before the catalog PDF is printed."""
        self.browser.url_to_pdf.return_value = True
        self.collector.reprint_refresh_pages(7, self.folder, _URL)
        warmed = self.browser.fetch_page_html.call_args.args[0]
        self.assertIn("ssa.gov", warmed)
        self.assertEqual(self.browser.url_to_pdf.call_args.args[1], self.folder / CATALOG_PDF_NAME)

    @patch("collectors.DataGovCollector.record_warning")
    def test_reprint_failure_is_a_warning(self, mock_warning: MagicMock) -> None:
        """A failed catalog print does not stop the refresh downloads."""
        self.browser.url_to_pdf.return_value = False
        self.collector.reprint_refresh_pages(7, self.folder, _URL)
        mock_warning.assert_called_once()

    def test_download_refresh_files_saves_planned_names(self) -> None:
        """Each reported file is saved under its planned name."""

        def download(url: str, dest: Path) -> tuple[int, bool]:
            dest.write_bytes(b"data")
            return 4, True

        self.browser.download_file.side_effect = download
        files = [PlannedFile("wait.csv", "https://www.ssa.gov/data/wait.csv", 4)]
        notes, deferred = self.collector.download_refresh_files(7, self.folder, files)
        self.assertTrue((self.folder / "wait.csv").is_file())
        self.assertFalse(deferred)
        self.assertFalse(any(note.startswith("Download failed") for note in notes))

    @patch("collectors.DataGovFileDownloader.record_error")
    def test_download_failure_is_reported(self, mock_error: MagicMock) -> None:
        """A failed download returns a ``Download failed`` note."""
        self.browser.download_file.return_value = (0, False)
        files = [PlannedFile("wait.csv", "https://www.ssa.gov/data/wait.csv", 4)]
        notes, _deferred = self.collector.download_refresh_files(7, self.folder, files)
        self.assertTrue(notes[0].startswith("Download failed"))
        mock_error.assert_called_once()

    @patch("collectors.DataGovCollector.record_error")
    def test_missing_browser_fails_the_refresh(self, mock_error: MagicMock) -> None:
        """Without a browser the refresh reports a failed download."""
        self.collector._page_downloader = None
        notes, _deferred = self.collector.download_refresh_files(7, self.folder, [])
        self.assertTrue(notes[0].startswith("Download failed"))
        mock_error.assert_called_once()


if __name__ == "__main__":
    unittest.main()
