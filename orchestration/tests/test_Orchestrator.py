"""
Unit tests for Orchestrator.
"""

import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, call, patch

from utils.Args import Args
from utils.Errors import PipelineFatal
from utils.Logger import Logger
from utils.SoftStop import SoftStop

from datetime import datetime, timedelta

from orchestration.Orchestrator import (
    Orchestrator,
    _BatchLevelCounter,
    _batch_finish_status,
    _format_duration,
    _format_eta_duration,
    _format_wall_clock,
    _log_batch_summary,
    _log_orchestrator_progress,
    _note_check_source_change,
    _merge_project_lists,
    _orchestration_batch,
    _progress_timing_suffix,
    _projects_in_status_order,
    _stop_requested,
    _BatchStats,
)


class TestOrchestrator(unittest.TestCase):
    """Test cases for Orchestrator."""

    def setUp(self) -> None:
        """Set up test environment before each test."""
        self._original_argv = sys.argv.copy()
        sys.argv = ["test", "noop"]
        Args.initialize()
        Logger.initialize(log_level="WARNING")
        # Avoid writing real debug/runs files during Orchestrator.run tests
        self._run_status_patcher = patch("orchestration.Orchestrator.RunStatus")
        self.mock_run_status = self._run_status_patcher.start()

    def tearDown(self) -> None:
        """Restore argv after each test."""
        self._run_status_patcher.stop()
        sys.argv = self._original_argv

    def test_stop_requested_false_when_no_stop_file(self) -> None:
        """_stop_requested() returns False when Args has no stop_file or file does not exist."""
        self.assertFalse(_stop_requested())
        with patch.object(Args, "stop_file", str(Path("/nonexistent/drp_stop"))):
            self.assertFalse(_stop_requested())

    def test_stop_requested_true_when_file_exists(self) -> None:
        """_stop_requested() returns True when Args.stop_file is set and file exists."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".stop") as f:
            stop_path = f.name
        try:
            with patch.object(Args, "stop_file", stop_path):
                self.assertTrue(_stop_requested())
        finally:
            Path(stop_path).unlink(missing_ok=True)

    def test_merge_project_lists_dedupes_sorts_and_limits(self) -> None:
        """_merge_project_lists dedupes by DRPID, sorts ASC, and applies num_rows."""
        list_a = [{"DRPID": 3}, {"DRPID": 1}]
        list_b = [{"DRPID": 1}, {"DRPID": 2}]
        merged = _merge_project_lists([list_a, list_b], None)
        self.assertEqual([p["DRPID"] for p in merged], [1, 2, 3])
        limited = _merge_project_lists([list_a, list_b], 2)
        self.assertEqual([p["DRPID"] for p in limited], [1, 2])

    def test_run_unknown_module_raises(self) -> None:
        """Test run() with unknown module raises ValueError with valid modules listed."""
        with self.assertRaises(ValueError) as cm:
            Orchestrator.run("unknown")
        self.assertIn("unknown", str(cm.exception))
        self.assertIn("noop", str(cm.exception))
        self.assertIn("source", str(cm.exception))
        self.assertIn("collect", str(cm.exception))
        self.assertIn("clean_inprogress", str(cm.exception))
        self.assertIn("collect_interactively", str(cm.exception))

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_sourcing_calls_sourcing_run(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """Test run("sourcing") instantiates Sourcing and calls run(-1)."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_sourcing_instance = MagicMock()
        mock_sourcing_cls = MagicMock(return_value=mock_sourcing_instance)
        mock_find_class.return_value = mock_sourcing_cls

        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("source")

        mock_storage_cls.initialize.assert_called_once()
        mock_find_class.assert_called_once_with("Sourcing")
        mock_sourcing_cls.assert_called_once()
        mock_sourcing_instance.run.assert_called_once_with(-1)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_cleanup_inprogress_calls_run_minus_one(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """Test run('cleanup_inprogress') instantiates CleanupInProgress and calls run(-1)."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_cleanup_instance = MagicMock()
        mock_cleanup_cls = MagicMock(return_value=mock_cleanup_instance)
        mock_find_class.return_value = mock_cleanup_cls

        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("clean_inprogress")

        mock_find_class.assert_called_once_with("CleanupInProgress")
        mock_cleanup_cls.assert_called_once()
        mock_cleanup_instance.run.assert_called_once_with(-1)

    @patch("orchestration.Orchestrator.record_error")
    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_collectors_appends_error_when_run_raises(
        self,
        mock_storage_cls: MagicMock,
        mock_find_class: MagicMock,
        mock_record_error: MagicMock,
    ) -> None:
        """Test run("collector") calls record_error when run() raises, and continues."""
        sys.argv = ["test", "noop"]
        Args._initialized = False
        Args.initialize(config_file=Path("/tmp/nonexistent_drp_test_config.json"))

        mock_storage = MagicMock()
        mock_storage.list_eligible_projects.return_value = [
            {"DRPID": 1, "source_url": "https://example.com"}
        ]
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.list_eligible_projects = mock_storage.list_eligible_projects

        mock_collector_instance = MagicMock()
        mock_collector_instance.run.side_effect = NotImplementedError(
            "collector run not yet implemented"
        )
        mock_collector_cls = MagicMock(return_value=mock_collector_instance)
        mock_find_class.return_value = mock_collector_cls

        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("collect")

        mock_storage_cls.initialize.assert_called_once()
        mock_storage.list_eligible_projects.assert_called_once_with("sourced", None, None, None)
        mock_find_class.assert_called_once_with("Collector")
        mock_collector_cls.assert_called_once()
        mock_collector_instance.run.assert_called_once_with(1)
        mock_record_error.assert_called_once()
        args = mock_record_error.call_args[0]
        self.assertEqual(args[0], 1)
        self.assertIn("not yet implemented", args[1])

    @patch("orchestration.Orchestrator.record_error")
    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_pipeline_fatal_stops_the_batch(
        self,
        mock_storage_cls: MagicMock,
        mock_find_class: MagicMock,
        mock_record_error: MagicMock,
    ) -> None:
        """A PipelineFatal from one project does not start the next project."""
        sys.argv = ["test", "noop"]
        Args._initialized = False
        Args.initialize(config_file=Path("/tmp/nonexistent_drp_test_config.json"))

        mock_storage = MagicMock()
        mock_storage.list_eligible_projects.return_value = [
            {"DRPID": 1, "source_url": "https://example.com/1"},
            {"DRPID": 2, "source_url": "https://example.com/2"},
        ]
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.list_eligible_projects = mock_storage.list_eligible_projects

        mock_instance = MagicMock()
        mock_instance.run.side_effect = PipelineFatal("disk full")
        mock_find_class.return_value = MagicMock(return_value=mock_instance)

        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            with self.assertRaises(PipelineFatal):
                Orchestrator.run("collect")

        mock_instance.run.assert_called_once_with(1)
        mock_record_error.assert_not_called()
        mock_storage_cls.update_record.assert_not_called()

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_collector_stamps_last_change_after_success(
        self,
        mock_storage_cls: MagicMock,
        mock_find_class: MagicMock,
    ) -> None:
        """Test a successful collector run records last_change and does not touch the sheet."""
        mock_storage = MagicMock()
        mock_storage.list_eligible_projects.return_value = [
            {"DRPID": 2, "source_url": "https://example.com/x"}
        ]
        mock_storage.get.return_value = {
            "DRPID": 2,
            "source_url": "https://example.com/x",
            "status": "collected",
        }
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.list_eligible_projects = mock_storage.list_eligible_projects
        mock_storage_cls.get = mock_storage.get

        mock_collector_instance = MagicMock()
        mock_collector_cls = MagicMock(return_value=mock_collector_instance)
        mock_find_class.return_value = mock_collector_cls

        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("collect")

        mock_collector_instance.run.assert_called_once_with(2)
        stamp = mock_storage_cls.update_record.call_args
        self.assertEqual(stamp.args[0], 2)
        self.assertRegex(
            stamp.args[1]["last_change"],
            r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$",
        )

    @patch("interactive_collector.dev_server.run_server")
    def test_run_interactive_collector_starts_app(self, mock_run_server: MagicMock) -> None:
        """Test run('interactive_collector') starts the dev server."""
        Orchestrator.run("collect_interactively")
        mock_run_server.assert_called_once()

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_noop_returns_early(self, mock_storage_cls: MagicMock, mock_find_class: MagicMock) -> None:
        """Test run('noop') never loads a module class and returns after logging."""
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("noop")
        mock_storage_cls.initialize.assert_called_once()
        mock_find_class.assert_not_called()

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_sourcing_with_delete_all_db_entries_clears_storage(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """Sourcing clears storage when delete_all_db_entries is true (e.g. from CLI or config)."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_sourcing_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_sourcing_instance)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls), \
             patch.object(Args, "delete_all_db_entries", True), \
             patch("orchestration.Orchestrator.Logger"):
            Orchestrator.run("source")
        mock_storage_cls.clear_all_records.assert_called_once()
        mock_sourcing_instance.run.assert_called_once_with(-1)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_sourcing_without_delete_all_does_not_clear(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """Sourcing does not clear when delete_all_db_entries is false (default)."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_sourcing_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_sourcing_instance)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls), \
             patch.object(Args, "delete_all_db_entries", False), \
             patch("orchestration.Orchestrator.Logger"):
            Orchestrator.run("source")
        mock_storage_cls.clear_all_records.assert_not_called()
        mock_sourcing_instance.run.assert_called_once_with(-1)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_upload_delete_all_true_does_not_clear_storage(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """delete_all_db_entries is ignored outside sourcing (e.g. upload)."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_upload_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_upload_instance)
        mock_storage_cls.list_eligible_projects.return_value = []
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls), \
             patch.object(Args, "delete_all_db_entries", True), \
             patch("orchestration.Orchestrator.Logger"):
            Orchestrator.run("upload")
        mock_storage_cls.clear_all_records.assert_not_called()

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_publisher_lists_uploaded_and_sheet_only_statuses(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """Test run('publisher') lists uploaded plus sheet-only statuses."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        # Return overlapping DRPIDs to test dedupe
        mock_storage_cls.list_eligible_projects.side_effect = [
            [{"DRPID": 2, "source_url": "https://a.com"}],
            [{"DRPID": 2, "source_url": "https://a.com"}],
            [{"DRPID": 3, "source_url": "https://b.com"}],
            [],
            [],
            [],
        ]
        mock_storage_cls.list_eligible_projects_with_status_prefix.return_value = []
        mock_pub_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_pub_instance)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("publish")
        self.assertEqual(mock_storage_cls.list_eligible_projects.call_count, 6)
        self.assertEqual(
            mock_storage_cls.list_eligible_projects_with_status_prefix.call_count, 2
        )
        mock_storage_cls.list_eligible_projects.assert_any_call("uploaded", None, None, None)
        mock_storage_cls.list_eligible_projects.assert_any_call("not_found", None, None, None)
        mock_storage_cls.list_eligible_projects.assert_any_call("no_links", None, None, None)
        mock_storage_cls.list_eligible_projects.assert_any_call("no dataset", None, None, None)
        mock_storage_cls.list_eligible_projects.assert_any_call("gigantic upload", None, None, None)
        mock_storage_cls.list_eligible_projects.assert_any_call("needs scripting", None, None, None)
        mock_storage_cls.list_eligible_projects_with_status_prefix.assert_any_call(
            "collector_hold - ", None, None, None, include_errored=False
        )
        mock_storage_cls.list_eligible_projects_with_status_prefix.assert_any_call(
            "collector hold - ", None, None, None, include_errored=False
        )
        self.assertEqual(mock_pub_instance.run.call_count, 2)  # DRPID 2 and 3

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_verify_upload_includes_errored_status(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """Test run('verify_upload') lists updated_inventory and updated_inventory-error."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.side_effect = [
            [{"DRPID": 1, "source_url": "https://a.com"}],
            [{"DRPID": 2, "source_url": "https://b.com"}],
        ]
        mock_verifier_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_verifier_instance)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("verify_upload")
        self.assertEqual(mock_storage_cls.list_eligible_projects.call_count, 2)
        mock_storage_cls.list_eligible_projects.assert_any_call(
            "updated_inventory", None, None, None
        )
        mock_storage_cls.list_eligible_projects.assert_any_call(
            "updated_inventory-error", None, None, None, include_errored=True
        )
        self.assertEqual(mock_verifier_instance.run.call_count, 2)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_check_source_lists_inventory_and_skips_recent(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """check_source lists updated_inventory and drops a recent last_source_check."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.return_value = [
            {"DRPID": 1, "source_url": "https://a.com", "last_source_check": None},
            {
                "DRPID": 2,
                "source_url": "https://b.com",
                "last_source_check": "2026-12-05 09:00:00",
            },
        ]
        instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=instance)
        Args._config["recheck_after_days"] = 30
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("check_source")
        mock_storage_cls.list_eligible_projects.assert_called_with(
            "updated_inventory", None, None, None
        )
        instance.run.assert_called_once_with(1)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_collect_refresh_lists_source_changed(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """collect --refresh selects source_changed instead of sourced."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.return_value = [
            {"DRPID": 14, "source_url": "https://www.fs.usda.gov/rds/archive/catalog/RDS-2026-0020"},
        ]
        instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=instance)
        previous = bool(getattr(Args, "refresh", False))
        Args._config["refresh"] = True
        try:
            with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
                Orchestrator.run("collect")
        finally:
            Args._config["refresh"] = previous
        mock_storage_cls.list_eligible_projects.assert_called_once_with(
            "source_changed", None, None, None
        )
        instance.run.assert_called_once_with(14)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_republish_refresh_lists_uploaded_refresh_rows(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """republish --refresh selects uploaded rows that have a collect date."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.return_value = [
            {
                "DRPID": 1,
                "source_url": "https://catalog.data.gov/dataset/one",
                "refresh_collect_date": "2026-12-24",
            },
            {
                "DRPID": 2,
                "source_url": "https://catalog.data.gov/dataset/two",
                "refresh_collect_date": None,
            },
        ]
        instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=instance)
        previous = bool(getattr(Args, "refresh", False))
        Args._config["refresh"] = True
        try:
            with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
                Orchestrator.run("republish")
        finally:
            Args._config["refresh"] = previous
        mock_find_class.assert_called_with("DataLumosRefreshRepublisher")
        mock_storage_cls.list_eligible_projects.assert_called_once_with(
            "uploaded", None, None, None
        )
        instance.run.assert_called_once_with(1)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_publish_skips_uploaded_refresh_rows(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """publish leaves uploaded refresh rows for republish --refresh."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.side_effect = [
            [
                {
                    "DRPID": 1,
                    "source_url": "https://refresh.example",
                    "refresh_collect_date": "2026-12-24",
                },
                {"DRPID": 2, "source_url": "https://first.example"},
            ],
            [],
            [],
            [],
            [],
            [],
        ]
        mock_storage_cls.list_eligible_projects_with_status_prefix.return_value = []
        instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=instance)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("publish")
        instance.run.assert_called_once_with(2)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_retry_lists_error_status_and_clears_errors_on_success(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """--retry selects sourced-error, restores sourced, clears errors on success."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.return_value = [
            {
                "DRPID": 5,
                "source_url": "https://a.com",
                "status": "sourced-error",
                "errors": "boom",
            }
        ]
        mock_storage_cls.get.return_value = {
            "DRPID": 5,
            "status": "collected",
            "errors": "boom",
        }
        mock_collector = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_collector)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls), patch.object(
            Args, "retry", True
        ):
            Orchestrator.run("collect")
        mock_storage_cls.list_eligible_projects.assert_called_once_with(
            "sourced-error", None, None, None, include_errored=True
        )
        mock_storage_cls.update_record.assert_any_call(5, {"status": "sourced"})
        mock_collector.run.assert_called_once_with(5)
        mock_storage_cls.update_record.assert_any_call(5, {"errors": None})

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_ids_filters_eligible_projects(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """--ids keeps only matching DRPIDs from the eligible list."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.return_value = [
            {"DRPID": 1, "source_url": "https://a.com"},
            {"DRPID": 2, "source_url": "https://b.com"},
            {"DRPID": 3, "source_url": "https://c.com"},
        ]
        mock_collector = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_collector)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls), patch.object(
            Args, "ids", [1, 3]
        ):
            Orchestrator.run("collect")
        self.assertEqual(mock_collector.run.call_count, 2)
        mock_collector.run.assert_any_call(1)
        mock_collector.run.assert_any_call(3)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_upload_lists_collected_and_large_file(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """Upload runs collected - large file projects before collected ones."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage

        def _eligible(status: str, *_args: object, **_kwargs: object) -> list:
            if status == "collected - large file":
                return [{"DRPID": 30, "source_url": "https://large.example"}]
            if status == "collected":
                return [
                    {"DRPID": 4, "source_url": "https://small.example"},
                    {"DRPID": 8, "source_url": "https://small2.example"},
                ]
            if status == "collected - refresh":
                return [{"DRPID": 12, "source_url": "https://refresh.example"}]
            return []

        mock_storage_cls.list_eligible_projects.side_effect = _eligible
        mock_upload_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_upload_instance)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("upload")
        mock_upload_instance.run.assert_has_calls([call(30), call(4), call(8), call(12)])
        self.assertEqual(mock_upload_instance.run.call_count, 4)
        mock_upload_instance.close.assert_called_once()

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_upload_num_rows_prefers_large_file(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """num_rows fills collected - large file before any collected project."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.return_value = [
            {"DRPID": 30, "source_url": "https://large.example"}
        ]
        mock_upload_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_upload_instance)
        with (
            patch("orchestration.Orchestrator.Storage", mock_storage_cls),
            patch.object(Args, "num_rows", 1),
        ):
            Orchestrator.run("upload")
        mock_storage_cls.list_eligible_projects.assert_called_once_with(
            "collected - xlarge", 1, None, None
        )
        mock_upload_instance.run.assert_called_once_with(30)

    def test_projects_in_status_order_keeps_groups(self) -> None:
        """Status groups stay in the given order and DRPID order inside a group."""
        calls: list[str] = []

        def _list(
            status: str,
            num_rows: int | None = None,
            **_kwargs: object,
        ) -> list:
            calls.append(status)
            if status == "collected - large file":
                rows = [{"DRPID": 9}, {"DRPID": 2}]
            else:
                rows = [{"DRPID": 1}, {"DRPID": 8}]
            if num_rows is not None:
                return rows[:num_rows]
            return rows

        with patch(
            "orchestration.Orchestrator._list_by_base_status",
            side_effect=_list,
        ):
            ordered = _projects_in_status_order(
                ["collected - large file", "collected"],
                num_rows=3,
                start_row=None,
                start_drpid=None,
                retry=False,
            )
        self.assertEqual([p["DRPID"] for p in ordered], [9, 2, 1])
        self.assertEqual(calls, ["collected - large file", "collected"])

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_upload_large_files_filters_by_file_size(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """Test run('upload_large_files') skips large-file projects at or above 25 GB."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.side_effect = [
            [
                {"DRPID": 1, "file_size": "10.0 GB", "status": "uploaded - large file"},
                {"DRPID": 2, "file_size": "25.0 GB", "status": "uploaded - large file"},
                {"DRPID": 3, "file_size": "30.0 GB", "status": "uploaded - large file"},
            ],
            [],
        ]
        mock_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_instance)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("upload_large_files")
        self.assertEqual(mock_storage_cls.list_eligible_projects.call_count, 2)
        mock_storage_cls.list_eligible_projects.assert_any_call(
            "uploaded - large file", None, None, None
        )
        mock_storage_cls.list_eligible_projects.assert_any_call(
            "uploaded - expanded", None, None, None
        )
        self.assertEqual(mock_instance.run.call_count, 1)
        mock_instance.run.assert_called_with(1)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_upload_large_files_honors_max_project_size(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """A raised max-project-size includes projects above the 25 GB default."""
        Args._config["max_project_size"] = "40"
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.side_effect = [
            [
                {"DRPID": 1, "file_size": "10.0 GB", "status": "uploaded - large file"},
                {"DRPID": 3, "file_size": "30.0 GB", "status": "uploaded - large file"},
                {"DRPID": 4, "file_size": "40.0 GB", "status": "uploaded - large file"},
            ],
            [],
        ]
        mock_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_instance)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("upload_large_files")
        self.assertEqual(
            [call.args[0] for call in mock_instance.run.call_args_list],
            [1, 3],
        )

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_upload_large_files_includes_expanded_any_size(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """uploaded - expanded projects are eligible regardless of file_size."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.side_effect = [
            [],
            [{"DRPID": 17, "file_size": "69.4 GB", "status": "uploaded - expanded"}],
        ]
        mock_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_instance)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("upload_large_files")
        mock_instance.run.assert_called_once_with(17)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_upload_large_files_num_rows_after_size_filter(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """num_rows applies after the 25 GB filter, not to the raw DB list."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.side_effect = [
            [
                {"DRPID": 17, "file_size": "69.4 GB", "status": "uploaded - large file"},
                {"DRPID": 156, "file_size": "7.1 GB", "status": "uploaded - large file"},
                {"DRPID": 195, "file_size": "1.3 GB", "status": "uploaded - large file"},
            ],
            [],
        ]
        mock_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_instance)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls), patch.object(
            Args, "num_rows", 1
        ):
            Orchestrator.run("upload_large_files")
        mock_instance.run.assert_called_once_with(156)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_publisher_respects_num_rows(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """Test run('publisher') limits projects to num_rows."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.side_effect = [
            [{"DRPID": i, "source_url": f"https://{i}.com"} for i in range(1, 6)],
            [],
            [],
            [],
            [],
            [],
        ]
        mock_storage_cls.list_eligible_projects_with_status_prefix.return_value = []
        mock_pub_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_pub_instance)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls), \
             patch.object(Args, "num_rows", 2):
            Orchestrator.run("publish")
        self.assertEqual(mock_pub_instance.run.call_count, 2)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_prereq_module_passes_start_row_start_drpid(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """Test run with prereq passes start_row and start_drpid to list_eligible_projects."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.return_value = []
        mock_find_class.return_value = MagicMock(return_value=MagicMock())
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls), \
             patch.object(Args, "start_row", 5), \
             patch.object(Args, "start_drpid", 100):
            Orchestrator.run("collect")
        mock_storage_cls.list_eligible_projects.assert_called_once_with("sourced", None, 5, 100)

    @patch("orchestration.Orchestrator._stop_requested")
    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_stop_requested_during_loop_exits(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock, mock_stop: MagicMock
    ) -> None:
        """Test run stops when _stop_requested returns True during single-threaded loop."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.get_instance.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.return_value = [
            {"DRPID": 1, "source_url": "https://one.com"},
            {"DRPID": 2, "source_url": "https://two.com"},
        ]
        run_count = 0
        def stop_after_first(*args, **kwargs):
            nonlocal run_count
            run_count += 1
            return run_count > 1
        mock_stop.side_effect = stop_after_first
        mock_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_instance)
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls):
            Orchestrator.run("collect")
        mock_instance.run.assert_called_once_with(1)

    def test_find_module_class_returns_sourcing(self) -> None:
        """Test _find_module_class finds Sourcing in the project."""
        from orchestration.Orchestrator import _find_module_class
        cls = _find_module_class("Sourcing")
        self.assertEqual(cls.__name__, "Sourcing")

    def test_list_pipeline_modules_excludes_legacy_sourcing_aliases(self) -> None:
        """UI module list includes sourcing/collector but not legacy aliases."""
        from orchestration.Orchestrator import list_pipeline_modules

        mods = list_pipeline_modules()
        self.assertIn("source", mods)
        self.assertIn("collect", mods)
        self.assertNotIn("adc_sourcing", mods)
        self.assertNotIn("catalog_collector", mods)
        self.assertNotIn("setup", mods)
        self.assertNotIn("survey_adc_globus", mods)
        self.assertNotIn("collect_adc_globus", mods)
        self.assertTrue(all(not name.endswith("_sourcing") for name in mods))

    def test_find_module_class_returns_collector(self) -> None:
        """Test _find_module_class finds Collector in the project."""
        from orchestration.Orchestrator import _find_module_class
        cls = _find_module_class("Collector")
        self.assertEqual(cls.__name__, "Collector")

    def test_list_pipeline_modules_excludes_legacy_collector_aliases(self) -> None:
        """UI module list includes collector but not legacy *_collector names."""
        from orchestration.Orchestrator import list_pipeline_modules

        mods = list_pipeline_modules()
        self.assertIn("collect", mods)
        self.assertIn("collect_interactively", mods)
        self.assertNotIn("catalog_collector", mods)
        self.assertNotIn("adc_collector", mods)
        self.assertNotIn("collect_adc_globus", mods)
        legacy = [
            name
            for name in mods
            if name.endswith("_collector")
        ]
        self.assertEqual(legacy, [])

    def test_find_module_class_returns_adc_globus_collector(self) -> None:
        """Test _find_module_class finds AdcGlobusCollector in the project."""
        from orchestration.Orchestrator import _find_module_class
        cls = _find_module_class("AdcGlobusCollector")
        self.assertEqual(cls.__name__, "AdcGlobusCollector")

    def test_find_module_class_returns_adc_globus_survey(self) -> None:
        """Test _find_module_class finds AdcGlobusSurvey in the project."""
        from orchestration.Orchestrator import _find_module_class
        cls = _find_module_class("AdcGlobusSurvey")
        self.assertEqual(cls.__name__, "AdcGlobusSurvey")

    def test_format_duration(self) -> None:
        """Duration uses whole minutes/seconds (no tenths)."""
        self.assertEqual(_format_duration(12.34), "12s")
        self.assertEqual(_format_duration(90.0), "1m 30s")
        self.assertEqual(_format_duration(3661.0), "1h 1m 1s")

    def test_format_eta_duration(self) -> None:
        """ETA remaining duration is hours and minutes."""
        self.assertEqual(_format_eta_duration(60), "1m")
        self.assertEqual(_format_eta_duration(3661), "1h 1m")
        self.assertEqual(_format_eta_duration(8 * 3600 + 37 * 60), "8h 37m")

    def test_format_wall_clock_today_and_other_day(self) -> None:
        """Wall clock is hhmm today, or mm-dd hhmm otherwise."""
        today = datetime.now().replace(hour=15, minute=34, second=0, microsecond=0)
        self.assertEqual(_format_wall_clock(today), "1534")
        other = (datetime.now() + timedelta(days=2)).replace(
            hour=23, minute=40, second=0, microsecond=0
        )
        self.assertEqual(
            _format_wall_clock(other),
            f"{other.strftime('%m-%d')} 2340",
        )

    def test_progress_timing_suffix_n_a_before_first_completion(self) -> None:
        """No average/ETA until at least one project has finished."""
        self.assertEqual(
            _progress_timing_suffix(0, 10, 5.0),
            "avg_per_project=n/a eta=n/a",
        )

    def test_progress_timing_suffix_avg_and_eta(self) -> None:
        """ETA is duration plus wall-clock finish as hhmm."""
        # 4 done in 40s → 10s avg; 6 remaining → 60s ETA
        fixed = datetime(2026, 10, 29, 14, 0, 0)
        self.assertEqual(
            _progress_timing_suffix(4, 10, 40.0, now=fixed),
            "avg_per_project=10s eta=1m (1401)",
        )

    def test_progress_timing_suffix_eta_includes_date_when_not_today(self) -> None:
        """Finish time on another day inserts mm-dd before hhmm."""
        # 1 done in 1h → 1h avg; 8 remaining → 8h ETA from 20:00 → next day 04:00
        fixed = datetime(2026, 10, 29, 20, 0, 0)
        self.assertEqual(
            _progress_timing_suffix(1, 9, 3600.0, now=fixed),
            "avg_per_project=1h 0m 0s eta=8h 0m (10-30 0400)",
        )

    @patch("orchestration.Orchestrator.Logger")
    def test_log_orchestrator_progress_includes_timing(
        self, mock_logger: MagicMock
    ) -> None:
        """Progress log includes avg_per_project and eta fields."""
        counter = _BatchLevelCounter()
        batch = _BatchStats(
            module="upload",
            counter=counter,
            projects_completed=2,
            started_at=time.perf_counter() - 20.0,
        )
        _log_orchestrator_progress(batch, display_index=3, total=10)
        msg = mock_logger.info.call_args[0][0]
        self.assertIn("Orchestrator progress: 3/10 projects", msg)
        self.assertIn("avg_per_project=", msg)
        self.assertIn("eta=", msg)
        self.assertNotIn("avg_per_project=n/a", msg)
        self.mock_run_status.update_progress.assert_called_once()
        progress_line = self.mock_run_status.update_progress.call_args[0][0]
        self.assertIn("3/10 projects", progress_line)
        kwargs = self.mock_run_status.update_progress.call_args.kwargs
        self.assertEqual(kwargs["errors"], 0)
        self.assertEqual(kwargs["warnings"], 0)
        self.assertIn("completed", kwargs)

    def test_batch_finish_status_stopped_when_soft_stop(self) -> None:
        """Soft-stop request maps to stopped even if an exception was raised."""
        with patch.object(SoftStop, "requested", return_value=True):
            self.assertEqual(_batch_finish_status(RuntimeError("x")), "stopped")
            self.assertEqual(_batch_finish_status(None), "stopped")

    def test_batch_finish_status_failed_or_completed(self) -> None:
        """Without soft-stop, exceptions are failed and clean exit is completed."""
        with patch.object(SoftStop, "requested", return_value=False):
            self.assertEqual(_batch_finish_status(RuntimeError("x")), "failed")
            self.assertEqual(_batch_finish_status(None), "completed")

    def test_orchestration_batch_starts_and_finishes_run_status(self) -> None:
        """_orchestration_batch writes RunStatus start and finish around the body."""
        with _orchestration_batch("collect", total=4) as batch:
            batch.note_project_finished()
        self.mock_run_status.start.assert_called_once_with("collect", total=4)
        self.mock_run_status.finish.assert_called_once()
        finish_kwargs = self.mock_run_status.finish.call_args.kwargs
        self.assertEqual(finish_kwargs["completed"], 1)
        self.assertEqual(finish_kwargs["status"], "completed")

    def test_batch_level_counter(self) -> None:
        """Test WARNING and ERROR records are counted."""
        import logging

        counter = _BatchLevelCounter()
        counter.filter(logging.LogRecord("x", logging.WARNING, "", 0, "w", (), None))
        counter.filter(logging.LogRecord("x", logging.ERROR, "", 0, "e", (), None))
        self.assertEqual(counter.warnings, 1)
        self.assertEqual(counter.errors, 1)

    def test_batch_level_counter_dedupes_per_project(self) -> None:
        """Multiple ERROR/WARNING lines for one DRPID count as one each."""
        import logging

        counter = _BatchLevelCounter()
        for message in ("first fail", "second fail", "third fail"):
            record = logging.LogRecord("x", logging.ERROR, "", 0, message, (), None)
            record.drpid = 9
            counter.filter(record)
        warn = logging.LogRecord("x", logging.WARNING, "", 0, "soft", (), None)
        warn.drpid = 9
        counter.filter(warn)
        counter.filter(warn)
        other = logging.LogRecord("x", logging.ERROR, "", 0, "other project", (), None)
        other.drpid = 10
        counter.filter(other)
        self.assertEqual(counter.errors, 2)
        self.assertEqual(counter.warnings, 1)

    @patch("orchestration.Orchestrator.Logger")
    def test_log_batch_summary(self, mock_logger: MagicMock) -> None:
        """Test batch summary log line includes counts and timing."""
        counter = _BatchLevelCounter()
        counter.errors = 2
        counter.warnings = 1
        stats = _BatchStats(module="upload", counter=counter, projects_completed=4)
        _log_batch_summary(stats, 40.0)
        msg = mock_logger.info.call_args[0][0]
        self.assertIn("module='upload'", msg)
        self.assertIn("completed=4", msg)
        self.assertIn("errors=2", msg)
        self.assertIn("warnings=1", msg)
        self.assertNotIn("changed=", msg)
        self.assertIn("elapsed=40s", msg)
        self.assertIn("avg_per_project=10s", msg)

    @patch("orchestration.Orchestrator.Logger")
    def test_log_batch_summary_counts_source_changes(self, mock_logger: MagicMock) -> None:
        """Source check adds a changed tally beside completed, errors, and warnings."""
        stats = _BatchStats(
            module="check_source",
            counter=_BatchLevelCounter(),
            projects_completed=8,
            projects_changed=3,
        )
        _log_batch_summary(stats, 80.0)
        msg = mock_logger.info.call_args[0][0]
        self.assertIn("completed=8 changed=3 errors=0 warnings=0", msg)

    @patch("orchestration.Orchestrator.Storage")
    def test_note_check_source_change_counts_only_source_changed(
        self, mock_storage: MagicMock
    ) -> None:
        """Only a source_changed row increments the source-check tally."""
        stats = _BatchStats(module="check_source", counter=_BatchLevelCounter())
        mock_storage.get.side_effect = [
            {"status": "source_changed"},
            {"status": "updated_inventory"},
            {"status": "source_changed"},
        ]
        _note_check_source_change("check_source", 14, stats)
        _note_check_source_change("check_source", 1, stats)
        _note_check_source_change("upload", 14, stats)
        self.assertEqual(stats.projects_changed, 1)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_logs_batch_summary(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """Test run() logs batch summary when project batch completes."""
        mock_storage = MagicMock()
        mock_storage.list_eligible_projects.return_value = [
            {"DRPID": 1, "source_url": "https://example.com/1"},
            {"DRPID": 2, "source_url": "https://example.com/2"},
        ]
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.list_eligible_projects = mock_storage.list_eligible_projects
        mock_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_instance)

        info_messages: list[str] = []
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls), patch(
            "orchestration.Orchestrator.Logger.info",
            side_effect=lambda msg, *a, **k: info_messages.append(msg),
        ):
            Orchestrator.run("collect")

        summary = [m for m in info_messages if "Orchestrator batch summary" in m]
        self.assertEqual(len(summary), 1)
        self.assertIn("completed=2", summary[0])
        self.assertIn("avg_per_project=", summary[0])

    @patch("orchestration.Orchestrator._stop_requested")
    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_run_stop_early_logs_partial_batch_summary(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock, mock_stop: MagicMock
    ) -> None:
        """Test batch summary reflects projects completed before stop."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.return_value = [
            {"DRPID": 1, "source_url": "https://one.com"},
            {"DRPID": 2, "source_url": "https://two.com"},
        ]
        run_count = 0

        def stop_after_first(*args, **kwargs):
            nonlocal run_count
            run_count += 1
            return run_count > 1

        mock_stop.side_effect = stop_after_first
        mock_instance = MagicMock()
        mock_find_class.return_value = MagicMock(return_value=mock_instance)

        info_messages: list[str] = []
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls), patch(
            "orchestration.Orchestrator.Logger.info",
            side_effect=lambda msg, *a, **k: info_messages.append(msg),
        ):
            Orchestrator.run("collect")

        summary = [m for m in info_messages if "Orchestrator batch summary" in m][0]
        self.assertIn("completed=1", summary)

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_keyboard_interrupt_still_logs_batch_summary(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """Ctrl-C during a project still emits the batch summary via finally."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.return_value = [
            {"DRPID": 1, "source_url": "https://one.com"},
            {"DRPID": 2, "source_url": "https://two.com"},
        ]
        mock_instance = MagicMock()
        mock_instance.run.side_effect = KeyboardInterrupt()
        mock_find_class.return_value = MagicMock(return_value=mock_instance)

        info_messages: list[str] = []
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls), patch(
            "orchestration.Orchestrator.Logger.info",
            side_effect=lambda msg, *a, **k: info_messages.append(msg),
        ):
            with self.assertRaises(KeyboardInterrupt):
                Orchestrator.run("collect")

        summary = [m for m in info_messages if "Orchestrator batch summary" in m]
        self.assertEqual(len(summary), 1)
        # Interrupted mid-project is not counted as completed
        self.assertIn("completed=0", summary[0])

    @patch("orchestration.Orchestrator._find_module_class")
    @patch("storage.Storage")
    def test_soft_stop_runs_current_project_then_stops(
        self, mock_storage_cls: MagicMock, mock_find_class: MagicMock
    ) -> None:
        """The first Ctrl-C finishes the project in progress and skips the rest."""
        mock_storage = MagicMock()
        mock_storage_cls.initialize.return_value = mock_storage
        mock_storage_cls.list_eligible_projects.return_value = [
            {"DRPID": 1, "source_url": "https://one.com"},
            {"DRPID": 2, "source_url": "https://two.com"},
        ]
        mock_instance = MagicMock()

        def on_run(drpid: int) -> None:
            if drpid == 1:
                SoftStop.handle(signal.SIGINT, None)

        mock_instance.run.side_effect = on_run
        mock_find_class.return_value = MagicMock(return_value=mock_instance)

        info_messages: list[str] = []
        with patch("orchestration.Orchestrator.Storage", mock_storage_cls), patch(
            "orchestration.Orchestrator.Logger.info",
            side_effect=lambda msg, *a, **k: info_messages.append(msg),
        ):
            Orchestrator.run("collect")

        self.assertEqual(mock_instance.run.call_args_list, [call(1)])
        self.assertTrue(
            any("stopping after the current project" in message for message in info_messages)
        )
        self.assertFalse(SoftStop.requested())
