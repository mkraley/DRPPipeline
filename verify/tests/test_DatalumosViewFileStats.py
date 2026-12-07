"""
Unit tests for DatalumosViewFileStats.
"""

import unittest
from unittest.mock import MagicMock, patch

from utils.Logger import Logger

from verify.DatalumosViewFileStats import (
    DatalumosViewFileStats,
    WORKSPACE_TABLE_READY_JS,
    _MAX_FOLDER_DEPTH,
    _stats_including_view_folders,
    format_verify_comparison,
    format_verify_success_message,
    set_records_per_page,
    sizes_within_tolerance,
    sum_sizes_text,
    verify_upload_counts,
)


class TestDatalumosViewFileStats(unittest.TestCase):
    """Tests for view page stat extraction and comparison."""

    def test_sum_sizes_text(self) -> None:
        """Test summing human-readable size strings."""
        self.assertEqual(sum_sizes_text(["1.0 MB", "500 B"]), 1024 * 1024 + 500)
        self.assertEqual(sum_sizes_text(["6.7 KB", "159 bytes"]), int(6.7 * 1024) + 159)
        self.assertIsNone(sum_sizes_text(["1.0 MB", "bad"]))

    def test_sizes_within_tolerance(self) -> None:
        """Relative 10% or absolute 1 MiB difference is accepted."""
        self.assertTrue(sizes_within_tolerance(1000, 1040))
        self.assertTrue(sizes_within_tolerance(1000, 960))
        self.assertTrue(sizes_within_tolerance(1000, 1060))  # within 10%
        self.assertFalse(sizes_within_tolerance(1000, 2_000_000))  # beyond 10% and 1 MiB
        self.assertTrue(sizes_within_tolerance(10_000_000, 10_900_000))  # within 1 MiB
        self.assertTrue(sizes_within_tolerance(0, 0))
        self.assertFalse(sizes_within_tolerance(0, 1))

    def test_verify_upload_counts_ok(self) -> None:
        """Test matching database and page stats produce no errors."""
        page_stats = DatalumosViewFileStats(file_count=3, total_bytes=1024)
        errors = verify_upload_counts(3, "1024", page_stats)
        self.assertEqual(errors, [])

    def test_verify_upload_counts_file_count_mismatch(self) -> None:
        """Test file count mismatch uses compact files=/size= format."""
        page_stats = DatalumosViewFileStats(file_count=2, total_bytes=1024)
        errors = verify_upload_counts(3, "1024", page_stats)
        self.assertEqual(len(errors), 1)
        self.assertIn("inventory mismatch", errors[0])
        self.assertIn("files=3/2", errors[0])
        self.assertIn("size=", errors[0])

    def test_verify_upload_counts_size_mismatch(self) -> None:
        """Test size mismatch beyond tolerance uses compact comparison."""
        page_stats = DatalumosViewFileStats(file_count=1, total_bytes=5_000_000)
        errors = verify_upload_counts(1, "1000", page_stats)
        self.assertEqual(len(errors), 1)
        self.assertIn("inventory mismatch", errors[0])
        self.assertIn("files=1/1", errors[0])
        self.assertRegex(errors[0], r"size=\d+(\.\d+)?\s+\w+/\d+(\.\d+)?\s+\w+")

    def test_verify_upload_counts_both_mismatches_one_message(self) -> None:
        """Count and size mismatches are reported in one comparison line."""
        page_stats = DatalumosViewFileStats(file_count=5, total_bytes=3 * 1024**3)
        errors = verify_upload_counts(6, "5.0 GB", page_stats)
        self.assertEqual(len(errors), 1)
        self.assertIn("files=6/5", errors[0])
        self.assertIn("size=", errors[0])

    def test_verify_upload_counts_page_error(self) -> None:
        """Test page extraction errors are reported."""
        page_stats = DatalumosViewFileStats(error="no_files_found")
        errors = verify_upload_counts(1, "1000", page_stats)
        self.assertEqual(errors, ["DataLumos page error: no_files_found"])

    def test_from_page_parses_files(self) -> None:
        """Test from_page sums sizes returned by page.evaluate."""
        page = MagicMock()
        page.evaluate.return_value = {
            "files": [
                {"name": "a.csv", "size": "1.0 KB"},
                {"name": "b.csv", "size": "1.0 KB"},
            ]
        }
        stats = DatalumosViewFileStats.from_page(page)
        self.assertIsNone(stats.error)
        self.assertEqual(stats.file_count, 2)
        self.assertEqual(stats.total_bytes, 2048)
        self.assertEqual(stats.file_names, ("a.csv", "b.csv"))
        self.assertEqual(stats.file_bytes, (("a.csv", 1024), ("b.csv", 1024)))
        self.assertEqual(stats.size_labels, (("a.csv", "1.0 KB"), ("b.csv", "1.0 KB")))

    @patch("verify.DatalumosViewFileStats.set_records_per_page", return_value=True)
    def test_from_page_counts_files_inside_folders(
        self, _mock_set_page_size: MagicMock
    ) -> None:
        """Folder rows are opened and their files are included in the total."""
        Logger.initialize(log_level="WARNING")
        page = MagicMock()
        page.url = "https://www.datalumos.org/datalumos/project/255543/version/V1/view"
        page.evaluate.side_effect = [
            {
                "files": [
                    {
                        "name": "Resource_Brief",
                        "size": "",
                        "isFolder": True,
                        "href": "?path=/datalumos/255543/fcr:versions/V1/Resource_Brief&type=folder",
                    },
                    {
                        "name": "project_metadata.json",
                        "size": "3.4 KB",
                        "isFolder": False,
                        "href": "?path=/datalumos/255543/fcr:versions/V1/project_metadata.json&type=file",
                    },
                ]
            },
            {
                "files": [
                    {"name": "brief.pdf", "size": "1.0 KB", "isFolder": False},
                    {"name": "notes.pdf", "size": "2.0 KB", "isFolder": False},
                ]
            },
        ]
        stats = DatalumosViewFileStats.from_page(page)
        self.assertIsNone(stats.error)
        self.assertEqual(stats.file_count, 3)
        self.assertEqual(
            stats.file_names,
            ("project_metadata.json", "brief.pdf", "notes.pdf"),
        )
        self.assertEqual(
            stats.total_bytes,
            int(3.4 * 1024) + 1024 + 2048,
        )
        opened = page.goto.call_args[0][0]
        self.assertIn("type=folder", opened)
        self.assertTrue(opened.startswith("https://www.datalumos.org/"))

    def test_folder_walk_stops_at_max_depth(self) -> None:
        """A folder nested past the depth limit is reported instead of followed."""
        entries = [
            {
                "name": "nested",
                "size": "",
                "href": "?path=/a&type=folder",
                "isFolder": "true",
            }
        ]
        stats = _stats_including_view_folders(
            MagicMock(), entries, depth=_MAX_FOLDER_DEPTH
        )
        self.assertEqual(stats.error, "folder_walk_too_deep")

    def test_from_page_parses_view_table_layout(self) -> None:
        """Test from_page handles published view table (table-striped, Name/Size headers)."""
        page = MagicMock()
        page.evaluate.return_value = {
            "files": [
                {"name": "RDS-2026-0034.zip", "size": "184.8 MB"},
                {"name": "readme.pdf", "size": "412.3 KB"},
            ]
        }
        stats = DatalumosViewFileStats.from_page(page)
        self.assertIsNone(stats.error)
        self.assertEqual(stats.file_count, 2)
        self.assertGreater(stats.total_bytes, 0)

    def test_format_verify_success_message(self) -> None:
        """Test success summary shows expected/actual files and size."""
        page_stats = DatalumosViewFileStats(file_count=5, total_bytes=194215627)
        message = format_verify_success_message(5, "185.2 MB", page_stats)
        self.assertEqual(
            message,
            format_verify_comparison(5, "185.2 MB", page_stats),
        )
        self.assertIn("files=5/5", message)
        self.assertIn("size=", message)

    def test_format_verify_comparison_order_is_db_then_datalumos(self) -> None:
        """Comparison is database/datalumos for both files and size."""
        page_stats = DatalumosViewFileStats(file_count=6, total_bytes=5 * 1024**3)
        message = format_verify_comparison(5, "3.0 GB", page_stats)
        self.assertEqual(message, "files=5/6 size=3.0 GB/5.0 GB")

    def test_from_page_handles_error_payload(self) -> None:
        """Test from_page surfaces JS error codes."""
        page = MagicMock()
        page.evaluate.return_value = {"error": "page_not_found"}
        stats = DatalumosViewFileStats.from_page(page)
        self.assertEqual(stats.error, "page_not_found")

    def test_workspace_table_ready_js_accepts_small_inventories(self) -> None:
        """Without Total of N, any rows count as ready (not rows > 10)."""
        self.assertIn("return rows > 0;", WORKSPACE_TABLE_READY_JS)
        self.assertNotIn("pageSize <= 10 ? rows > 0 : rows > 10", WORKSPACE_TABLE_READY_JS)
        self.assertIn("Total of", WORKSPACE_TABLE_READY_JS)

    def test_set_records_per_page_absent(self) -> None:
        """When the pager dropdown is missing, return False and do nothing."""
        page = MagicMock()
        page.query_selector.return_value = None
        self.assertFalse(set_records_per_page(page))
        self.assertEqual(page.query_selector.call_count, len(("#pageSizeOptions", "#recordsPerPage")))
        page.wait_for_load_state.assert_not_called()

    def test_set_records_per_page_already_set(self) -> None:
        """When dropdown is already 100, still wait for workspace rows to load."""
        page = MagicMock()
        select = MagicMock()
        select.input_value.return_value = "100"

        def query_selector(selector: str) -> MagicMock | None:
            if selector == "#pageSizeOptions":
                return None
            if selector == "#recordsPerPage":
                return select
            return None

        page.query_selector.side_effect = query_selector
        with patch(
            "verify.DatalumosViewFileStats.wait_for_workspace_file_table"
        ) as mock_wait:
            self.assertTrue(set_records_per_page(page))
            select.select_option.assert_not_called()
            mock_wait.assert_called_once_with(page, page_size=100)
        page.wait_for_load_state.assert_not_called()

    def test_set_records_per_page_selects_100_on_view_page(self) -> None:
        """When view-page dropdown is present at 10, select 100 and wait."""
        page = MagicMock()
        select = MagicMock()
        select.input_value.return_value = "10"
        page.query_selector.return_value = select
        nav_cm = MagicMock()
        nav_cm.__enter__ = MagicMock(return_value=None)
        nav_cm.__exit__ = MagicMock(return_value=False)
        page.expect_navigation.return_value = nav_cm
        self.assertTrue(set_records_per_page(page))
        select.select_option.assert_called_once_with("100")
        page.expect_navigation.assert_called_once()
        page.wait_for_load_state.assert_called_once_with(
            "networkidle", timeout=120000
        )
        page.wait_for_selector.assert_called_once_with(
            "#pageSizeOptions", state="attached", timeout=60000
        )

    @patch("verify.DatalumosViewFileStats.wait_for_workspace_file_table")
    def test_set_records_per_page_selects_100_on_workspace(
        self, mock_wait_table: MagicMock
    ) -> None:
        """When workspace dropdown is present at 10, select 100 and wait for rows."""
        page = MagicMock()
        select = MagicMock()
        select.input_value.return_value = "10"

        def query_selector(selector: str) -> MagicMock | None:
            if selector == "#pageSizeOptions":
                return None
            if selector == "#recordsPerPage":
                return select
            return None

        page.query_selector.side_effect = query_selector
        nav_cm = MagicMock()
        nav_cm.__enter__ = MagicMock(return_value=None)
        nav_cm.__exit__ = MagicMock(return_value=False)
        page.expect_navigation.return_value = nav_cm
        self.assertTrue(set_records_per_page(page))
        select.select_option.assert_called_once_with("100")
        page.expect_navigation.assert_not_called()
        mock_wait_table.assert_called_once_with(page, page_size=100)
        page.wait_for_load_state.assert_not_called()

    def test_from_page_retries_after_navigation_race(self) -> None:
        """from_page retries evaluate when the pager navigation destroys context."""
        page = MagicMock()
        page.evaluate.side_effect = [
            Exception("Page.evaluate: Execution context was destroyed, most likely because of a navigation"),
            {
                "files": [
                    {"name": "a.csv", "size": "1.0 KB"},
                ]
            },
        ]
        stats = DatalumosViewFileStats.from_page(page)
        self.assertIsNone(stats.error)
        self.assertEqual(stats.file_count, 1)
        self.assertEqual(page.evaluate.call_count, 2)
        self.assertEqual(page.wait_for_load_state.call_count, 2)


if __name__ == "__main__":
    unittest.main()
