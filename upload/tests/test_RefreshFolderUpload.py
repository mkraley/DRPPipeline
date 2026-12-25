"""Tests for archiving replaced files during a refresh upload."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from upload.RefreshFolderUpload import RefreshFolderUpload


class TestRefreshFolderUpload(unittest.TestCase):
    """Replaced files move into the dated folder before the new copy is uploaded."""

    def test_changed_file_is_moved_then_uploaded(self) -> None:
        """A top-level file with the same name is archived first."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "f2.txt").write_text("new", encoding="utf-8-sig")
            (folder / "f4.txt").write_text("added", encoding="utf-8-sig")
            (folder / "Update History.txt").write_text("history", encoding="utf-8-sig")
            upload = _upload_with_names(
                top={"f1.txt", "f2.txt", "f3.txt"},
                archived=set(),
            )
            upload.upload_project(
                {"refresh_collect_date": "2026-12-24"},
                "9",
                folder,
            )
        upload._folders.ensure_folder.assert_called_once_with(
            "/datalumos/9", "20261224_UpdateHistory"
        )
        upload._folders.move_file.assert_called_once_with(
            "/datalumos/9/f2.txt",
            "/datalumos/9/20261224_UpdateHistory",
        )
        uploaded = [call.args[1][0].name for call in upload._files.upload_files.call_args_list]
        self.assertEqual(uploaded[-1], "Update History.txt")
        self.assertEqual(set(uploaded[:-1]), {"f2.txt", "f4.txt"})
        history_call = upload._files.upload_files.call_args_list[-1]
        self.assertEqual(
            history_call.kwargs["resource"],
            "/datalumos/9/20261224_UpdateHistory",
        )

    def test_retry_does_not_move_the_new_copy(self) -> None:
        """When the old copy is already archived, the top-level file stays."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "f2.txt").write_text("new", encoding="utf-8-sig")
            (folder / "Update History.txt").write_text("history", encoding="utf-8-sig")
            upload = _upload_with_names(
                top={"f2.txt", "20261224_UpdateHistory"},
                archived={"f2.txt", "Update History.txt"},
            )
            upload.upload_project(
                {"refresh_collect_date": "2026-12-24"},
                "9",
                folder,
            )
        upload._folders.move_file.assert_not_called()
        upload._files.upload_files.assert_not_called()


def _upload_with_names(top: set[str], archived: set[str]) -> RefreshFolderUpload:
    """Build an uploader whose DataLumos lists are fixed."""
    with patch("upload.RefreshFolderUpload.DataLumosDepositClient"), patch(
        "upload.RefreshFolderUpload.DepositFolderEdit"
    ) as folder_cls, patch("upload.RefreshFolderUpload.DepositFileUpload"):
        upload = RefreshFolderUpload(MagicMock(), "token")
    upload._folders = folder_cls.return_value
    upload._folders.ensure_folder.return_value = "/datalumos/9/20261224_UpdateHistory"
    upload._folders.names.side_effect = [top, archived]
    upload._files = MagicMock()
    upload._client = MagicMock()
    return upload
