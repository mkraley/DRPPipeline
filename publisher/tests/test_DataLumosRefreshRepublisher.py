"""Tests for DataLumosRefreshRepublisher."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from publisher.DataLumosRefreshRepublisher import DataLumosRefreshRepublisher
from publisher.DataLumosRepublisher import STATUS_UPDATED_INVENTORY
from storage import Storage
from utils.Args import Args
from utils.Logger import Logger


class TestDataLumosRefreshRepublisher(unittest.TestCase):
    """Refresh republish posts the next version and a dated title."""

    def setUp(self) -> None:
        """Initialize Args, Logger, and temp Storage."""
        self._original_argv = sys.argv.copy()
        sys.argv = ["test", "republish"]
        Args._initialized = False
        Args._config = {}
        Args._parsed_args = {}
        Args.initialize()
        Logger.initialize(log_level="WARNING")
        self.temp_dir = Path(tempfile.mkdtemp())
        self.storage = Storage.initialize(
            "StorageSQLLite", db_path=self.temp_dir / "test.db"
        )
        self.module = DataLumosRefreshRepublisher()

    def tearDown(self) -> None:
        """Restore argv and reset Storage/Args."""
        sys.argv = self._original_argv
        self.storage.close()
        Storage.reset()
        Args._initialized = False
        if self.temp_dir.exists():
            import shutil

            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _refresh_record(self, published_version: str = "V1") -> int:
        """Create an uploaded refresh row and return its DRPID."""
        drpid = Storage.create_record("https://example.gov/refresh")
        Storage.update_record(
            drpid,
            {
                "status": "uploaded",
                "datalumos_id": "257847",
                "published_url": (
                    "https://www.datalumos.org/datalumos/project/257847/"
                    f"version/{published_version}/view"
                ),
                "refresh_collect_date": "2026-12-24",
                "file_size": "1.5 MB",
                "num_files": 10,
            },
        )
        return drpid

    def test_prepare_sets_v2_title_from_collect_date(self) -> None:
        """A V1 project publishes V2 with the collect date in the title."""
        drpid = self._refresh_record()
        project = Storage.get(drpid) or {}
        self.assertTrue(self.module._prepare_refresh_version(drpid, project))
        self.assertEqual(self.module._version_title(), "V2 2026-12-24")
        self.assertEqual(self.module._sheet_download_version(), "V2")
        self.assertEqual(
            self.module._published_view_url("257847"),
            "https://www.datalumos.org/datalumos/project/257847/version/V2/view",
        )

    def test_prepare_sets_v3_when_already_on_v2(self) -> None:
        """A later refresh publishes the next version."""
        drpid = self._refresh_record("V2")
        project = Storage.get(drpid) or {}
        self.assertTrue(self.module._prepare_refresh_version(drpid, project))
        self.assertEqual(self.module._version_title(), "V3 2026-12-24")
        self.assertEqual(self.module._sheet_download_version(), "V3")

    def test_missing_collect_date_records_error(self) -> None:
        """A refresh row without a collect date is not published."""
        drpid = Storage.create_record("https://example.gov/nodate")
        Storage.update_record(
            drpid,
            {
                "status": "uploaded",
                "datalumos_id": "1",
                "published_url": (
                    "https://www.datalumos.org/datalumos/project/1/version/V1/view"
                ),
            },
        )
        self.module.run(drpid)
        project = Storage.get(drpid) or {}
        self.assertIn("refresh_collect_date", project.get("errors") or "")

    def test_publish_posts_refresh_title(self) -> None:
        """The deposit publish call sends the dated version title."""
        drpid = self._refresh_record()
        project = Storage.get(drpid) or {}
        self.module._prepare_refresh_version(drpid, project)
        client = MagicMock()
        client.view_is_public.return_value = True
        self.module._publish_client = MagicMock(return_value=client)  # type: ignore[method-assign]

        success, message = self.module._publish_over_http(MagicMock(), drpid)

        self.assertTrue(success)
        self.assertIsNone(message)
        client.publish_project.assert_called_once_with("257847", "V2 2026-12-24")
        client.view_is_public.assert_called_once_with(
            "https://www.datalumos.org/datalumos/project/257847/version/V2/view"
        )

    @patch.object(DataLumosRefreshRepublisher, "_update_google_sheet_if_configured")
    @patch.object(DataLumosRefreshRepublisher, "_publish_workspace", return_value=(True, None))
    @patch.object(
        DataLumosRefreshRepublisher,
        "_uploads_incomplete_on_project_page",
        return_value=None,
    )
    @patch.object(DataLumosRefreshRepublisher, "_pre_publish_gate", return_value=None)
    def test_run_sets_updated_inventory_and_v2_url(
        self,
        mock_gate: MagicMock,
        mock_ready: MagicMock,
        mock_publish: MagicMock,
        mock_sheet: MagicMock,
    ) -> None:
        """A successful refresh republish stores the V2 URL."""
        drpid = self._refresh_record()
        page = MagicMock()
        self.module._session = MagicMock()
        self.module._session.ensure_browser.return_value = page

        with patch("upload.DataLumosAuthenticator.wait_for_human_verification"):
            self.module.run(drpid)

        project = Storage.get(drpid) or {}
        self.assertEqual(project["status"], STATUS_UPDATED_INVENTORY)
        self.assertEqual(
            project["published_url"],
            "https://www.datalumos.org/datalumos/project/257847/version/V2/view",
        )
        mock_gate.assert_called_once()
        mock_publish.assert_called_once()
        mock_sheet.assert_called_once()
        del mock_ready
