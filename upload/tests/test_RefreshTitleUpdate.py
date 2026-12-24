"""Tests for posting a changed title during a refresh upload."""

from __future__ import annotations

import sys
import unittest
from unittest.mock import MagicMock, patch

from upload.RefreshTitleUpdate import RefreshTitleUpdate
from utils.Args import Args
from utils.Logger import Logger


class TestRefreshTitleUpdate(unittest.TestCase):
    """A refresh writes the catalog title unless DataLumos was edited by hand."""

    def setUp(self) -> None:
        """Args and logging are required by the form filler."""
        self._argv = sys.argv.copy()
        sys.argv = ["test", "noop"]
        Args.initialize()
        Logger.initialize(log_level="ERROR", log_file=False)

    def tearDown(self) -> None:
        sys.argv = self._argv

    def test_unchanged_title_is_not_opened(self) -> None:
        """The project page stays closed when the catalog title did not change."""
        page = MagicMock()
        RefreshTitleUpdate(page).apply("11", {"title": "Air"}, "Air")
        page.goto.assert_not_called()

    def test_hand_edited_title_is_kept(self) -> None:
        """A DataLumos title that differs from the published title is left alone."""
        page = MagicMock()
        reporter = MagicMock()
        filler = MagicMock()
        filler.current_project_title.return_value = "Hand title"
        with patch("upload.DataLumosFormFiller.DataLumosFormFiller", return_value=filler):
            RefreshTitleUpdate(page).apply(
                "11",
                {"title": "New catalog title"},
                "Old catalog title",
                reporter,
            )
        filler.update_project_title.assert_not_called()
        reporter.warn.assert_called_once()
        self.assertIn("hand-edited title", reporter.warn.call_args.args[0])

    def test_catalog_title_is_saved(self) -> None:
        """When DataLumos still has the published title, the new title is saved."""
        page = MagicMock()
        filler = MagicMock()
        filler.current_project_title.return_value = "Old catalog title"
        with patch("upload.DataLumosFormFiller.DataLumosFormFiller", return_value=filler):
            RefreshTitleUpdate(page).apply(
                "11",
                {"title": "New catalog title"},
                "Old catalog title",
            )
        filler.update_project_title.assert_called_once_with("New catalog title")
