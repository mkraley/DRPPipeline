"""Tests for catalog metadata and file diffs."""

import unittest

from check_source.CatalogDiff import diff_catalog
from check_source.ChangeReport import CatalogFile
from storage.SourceSnapshotStore import SnapshotFile


class TestCatalogDiff(unittest.TestCase):
    """Diff stored metadata and files against a catalog listing."""

    def test_metadata_and_new_file(self) -> None:
        """A new title and a file missing from DataLumos are changes."""
        report = diff_catalog(
            {"title": "Old title", "summary": "Same"},
            {"title": "New title", "summary": "Same"},
            [_zip()],
            {},
            [],
            "2026-05-26",
        )
        self.assertEqual(report.metadata_before["title"], "Old title")
        self.assertEqual(report.metadata_after["title"], "New title")
        self.assertEqual(report.added[0].relative_path, "data.zip")
        self.assertTrue(report.has_changes())

    def test_matching_published_file_is_unchanged(self) -> None:
        """The same name and size against DataLumos is not a file change."""
        report = diff_catalog(
            {"title": "Title"},
            {"title": "Title"},
            [_zip()],
            {"data.zip": 1000},
            [],
            "2026-05-26",
        )
        self.assertFalse(report.has_changes())
        self.assertEqual(report.added, [])
        self.assertEqual(report.changed, [])

    def test_sidecar_on_datalumos_is_not_deleted(self) -> None:
        """Generated page PDFs are not treated as removed catalog files."""
        report = diff_catalog(
            {},
            {},
            [],
            {"catalog_detail.pdf": 10, "extra.csv": 20},
            [],
            "2026-05-26",
        )
        self.assertEqual(report.deleted, ["extra.csv"])

    def test_snapshot_detects_size_change(self) -> None:
        """A later check compares the catalog with the stored snapshot."""
        report = diff_catalog(
            {},
            {},
            [_zip()],
            {},
            [SnapshotFile("data.zip", "https://example.com/data.zip", 500)],
            "2026-05-26",
        )
        self.assertEqual(report.changed[0].relative_path, "data.zip")
        self.assertIn("length changed from 500 to 1000", report.change_notes()[0])

    def test_snapshot_mod_date_names_the_previous_date(self) -> None:
        """A later check compares the new mod date with the stored one."""
        dated = CatalogFile(
            "data.zip",
            "https://example.com/data.zip",
            1000,
            last_modified="2026-12-01",
        )
        report = diff_catalog(
            {},
            {},
            [dated],
            {},
            [SnapshotFile("data.zip", "https://example.com/data.zip", 1000, last_modified="2026-11-12")],
            "2026-05-26",
        )
        self.assertEqual(
            report.change_notes(),
            ["data.zip: mod date was 2026-12-01 vs previous mod date of 2026-11-12"],
        )

    def test_rounded_label_allows_only_its_last_digit(self) -> None:
        """17.6 MB covers the exact length; 90 KB does not cover a 5 MB file."""
        same = CatalogFile("data.zip", "https://example.com/data.zip", 18_473_531)
        quiet = diff_catalog(
            {},
            {},
            [same],
            {"data.zip": (18_454_937, "17.6 MB")},
            [],
            "2026-05-26",
        )
        self.assertEqual(quiet.changed, [])
        grown = CatalogFile("data.zip", "https://example.com/data.zip", 5_485_481)
        report = diff_catalog(
            {},
            {},
            [grown],
            {"data.zip": (92_160, "90 KB")},
            [],
            "2026-05-26",
        )
        self.assertIn("length changed from 92160 to 5485481", report.change_notes()[0])

    def test_size_must_match_exactly(self) -> None:
        """A size inside the old 10 percent band is still a change."""
        report = diff_catalog(
            {},
            {},
            [_zip()],
            {"data.zip": 1050},
            [],
            "2026-05-26",
        )
        self.assertEqual(report.changed[0].relative_path, "data.zip")
        self.assertIn("length changed from 1050 to 1000", report.history_section("V2", "2026-12-07"))

    def test_newer_mod_date_changes_an_equal_size(self) -> None:
        """A later modification date is a change when the byte counts match."""
        dated = CatalogFile(
            "data.zip",
            "https://example.com/data.zip",
            1000,
            last_modified="2026-11-12",
        )
        report = diff_catalog({}, {}, [dated], {"data.zip": 1000}, [], "2026-05-26")
        self.assertEqual(report.changed[0].relative_path, "data.zip")
        self.assertEqual(
            report.change_notes(),
            ["data.zip: mod date was 2026-11-12 vs last download date of 2026-05-26"],
        )

    def test_html_download_ignores_size(self) -> None:
        """An HTML file saved as PDF is not changed just because sizes differ."""
        html = CatalogFile(
            "notes.pdf",
            "https://example.com/notes.html",
            size_bytes=None,
            size_comparable=False,
        )
        report = diff_catalog(
            {},
            {},
            [html],
            {"notes.pdf": 99999},
            [],
            "2026-05-26",
        )
        self.assertFalse(report.has_changes())


def _zip() -> CatalogFile:
    """One comparable catalog zip."""
    return CatalogFile("data.zip", "https://example.com/data.zip", 1000)
