"""Tests for leaving pending manual downloads out of source-check reports."""

import unittest

from check_source.ChangeReport import CatalogFile, ChangeReport
from check_source.PendingManualDownloads import (
    pending_manual_names,
    without_pending_manual_downloads,
)

_NOTES = (
    "Skipped download (>1GB): HSRPSSS_ED_AL.zip (7.4 GB) - download manually: https://x/AL.zip\n"
    "Skipped download (>1GB): HSRPSSS_ED_AZ.zip (13.4 GB) - download manually: https://x/AZ.zip"
)


class TestPendingManualDownloads(unittest.TestCase):
    """Skip-note files absent from DataLumos are not reported as changes."""

    def test_names_exclude_files_already_published(self) -> None:
        """A skipped file that was later uploaded is no longer pending."""
        self.assertEqual(pending_manual_names(_NOTES, {"HSRPSSS_ED_AZ.zip": 1}), {"HSRPSSS_ED_AL.zip"})

    def test_no_notes_means_nothing_pending(self) -> None:
        """Projects without skip notes are untouched."""
        report = ChangeReport(added=[CatalogFile("a.zip", "https://x/a.zip")])
        self.assertIs(without_pending_manual_downloads(report, None, {}), report)

    def test_drops_pending_added_and_changed(self) -> None:
        """Pending names are removed from both the added and changed lists."""
        report = ChangeReport(
            added=[CatalogFile("HSRPSSS_ED_AL.zip", "https://x/AL.zip"), CatalogFile("new.csv", "https://x/n")],
            changed=[CatalogFile("HSRPSSS_ED_AZ.zip", "https://x/AZ.zip")],
        )
        kept = without_pending_manual_downloads(report, _NOTES, {})
        self.assertEqual([item.relative_path for item in kept.added], ["new.csv"])
        self.assertEqual(kept.changed, [])


if __name__ == "__main__":
    unittest.main()
