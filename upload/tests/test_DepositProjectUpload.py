"""Unit tests for production deposit-API project creation."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from upload.DepositProjectUpload import DepositProjectUpload


class TestDepositProjectUpload(unittest.TestCase):
    """Production create uses the real title and does not write a request log."""

    def test_create_posts_the_production_title_without_a_request_log(self) -> None:
        """The client is constructed with no log file and a title that is not marked TRIAL."""
        page = MagicMock()
        with patch("upload.DepositProjectUpload.DataLumosDepositClient") as client_cls:
            client = client_cls.return_value
            client.create_project.return_value = "/datalumos/259600"
            workspace_id = DepositProjectUpload(page).create(
                {"title": "River gauges", "summary": "A set."}
            )
        client_cls.assert_called_once_with(page, log_path=None, token="")
        client.ensure_deposit_page.assert_called_once_with(None)
        title = client.create_project.call_args.args[0]
        self.assertNotIn("TRIAL", title)
        self.assertIn("River gauges", title)
        self.assertEqual(workspace_id, "259600")

    def test_fill_reuses_the_client(self) -> None:
        """Metadata is posted on the project path through the same client."""
        page = MagicMock()
        project = {"title": "River gauges", "summary": "A set."}
        with patch("upload.DepositProjectUpload.DataLumosDepositClient") as client_cls:
            client_cls.return_value.create_project.return_value = "/datalumos/11"
            with patch("upload.DepositProjectUpload.DepositMetadataWriter") as writer_cls:
                upload = DepositProjectUpload(page)
                upload.create(project)
                upload.fill("11", project)
        self.assertEqual(client_cls.call_count, 1)
        path, metadata, published = writer_cls.return_value.fill_metadata.call_args.args
        self.assertEqual(path, "/datalumos/11")
        self.assertNotIn("TRIAL", metadata.title)
        self.assertIsNone(published)

    def test_refresh_warns_when_a_kept_field_changed_in_the_catalog(self) -> None:
        """A hand-edited summary the catalog also changed is reported, not posted."""
        project = {
            "DRPID": 7,
            "status": "collected - refresh",
            "title": "River gauges",
            "summary": "New catalog text.",
        }
        reporter = MagicMock()
        with patch("upload.DepositProjectUpload.DataLumosDepositClient"), patch(
            "upload.HandEditGuard._metadata_before",
            return_value={"summary": "Old catalog text."},
        ), patch("upload.RefreshTitleUpdate.RefreshTitleUpdate"), patch(
            "upload.DepositProjectUpload.DepositMetadataWriter"
        ) as writer_cls:
            writer_cls.return_value.fill_metadata.return_value = {"summary"}
            DepositProjectUpload(MagicMock()).fill("11", project, reporter)
        published = writer_cls.return_value.fill_metadata.call_args.args[2]
        self.assertEqual(published.summary, "Old catalog text.")
        reporter.warn.assert_called_once()
        self.assertIn("hand-edited summary", reporter.warn.call_args.args[0])

    def test_refresh_does_not_warn_when_the_catalog_kept_the_field(self) -> None:
        """A hand edit with no catalog change is kept quietly."""
        project = {"DRPID": 7, "status": "collected - refresh", "summary": "Same."}
        reporter = MagicMock()
        with patch("upload.DepositProjectUpload.DataLumosDepositClient"), patch(
            "upload.HandEditGuard._metadata_before", return_value={}
        ), patch("upload.RefreshTitleUpdate.RefreshTitleUpdate"), patch(
            "upload.DepositProjectUpload.Logger"
        ), patch(
            "upload.DepositProjectUpload.DepositMetadataWriter"
        ) as writer_cls:
            writer_cls.return_value.fill_metadata.return_value = {"summary"}
            DepositProjectUpload(MagicMock()).fill("11", project, reporter)
        reporter.warn.assert_not_called()

    def test_refresh_update_stamp_is_not_a_catalog_notes_change(self) -> None:
        """The Updated stamp alone does not warn that catalog notes changed."""
        project = {
            "DRPID": 7,
            "status": "collected - refresh",
            "collection_notes": "Same notes.",
            "download_date": "2026-01-02",
            "last_source_check": "2026-12-08 11:00:00",
        }
        reporter = MagicMock()
        with patch("upload.DepositProjectUpload.DataLumosDepositClient"), patch(
            "upload.HandEditGuard._metadata_before", return_value={}
        ), patch("upload.RefreshTitleUpdate.RefreshTitleUpdate"), patch(
            "upload.DepositProjectUpload.Logger"
        ), patch(
            "upload.DepositProjectUpload.DepositMetadataWriter"
        ) as writer_cls:
            writer_cls.return_value.fill_metadata.return_value = {"notes"}
            DepositProjectUpload(MagicMock()).fill("11", project, reporter)
        reporter.warn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
