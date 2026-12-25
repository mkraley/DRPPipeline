"""Tests for DataLumos folder create, list, and move calls."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from upload.DepositFolderEdit import DepositFolderEdit


class TestDepositFolderEdit(unittest.TestCase):
    """Create and move use the workspace GET calls."""

    def test_missing_folder_is_created(self) -> None:
        """A folder that is not listed is created under the project."""
        client = MagicMock()
        client._call.side_effect = [
            {"pageRecords": [{"title": "f1.txt", "resourcePath": "/datalumos/9/f1.txt"}]},
            "20261224_UpdateHistory",
        ]
        path = DepositFolderEdit(client).ensure_folder(
            "/datalumos/9", "20261224_UpdateHistory"
        )
        self.assertEqual(path, "/datalumos/9/20261224_UpdateHistory")
        create_url = client._call.call_args_list[1].args[1]
        self.assertIn("/createContainer?", create_url)
        self.assertIn("name=20261224_UpdateHistory", create_url)

    def test_existing_folder_is_not_created_again(self) -> None:
        """A folder already on the project is reused."""
        client = MagicMock()
        client._call.return_value = {
            "pageRecords": [{"title": "20261224_UpdateHistory", "resourcePath": ""}]
        }
        DepositFolderEdit(client).ensure_folder("/datalumos/9", "20261224_UpdateHistory")
        self.assertEqual(client._call.call_count, 1)

    def test_move_sends_from_and_to(self) -> None:
        """Move names the file path and the destination folder."""
        client = MagicMock()
        client._call.return_value = "/datalumos/9/20261224_UpdateHistory/f2.txt"
        DepositFolderEdit(client).move_file(
            "/datalumos/9/f2.txt",
            "/datalumos/9/20261224_UpdateHistory",
        )
        url = client._call.call_args.args[1]
        self.assertIn("/movePath?", url)
        self.assertIn("from=", url)
        self.assertIn("to=", url)
