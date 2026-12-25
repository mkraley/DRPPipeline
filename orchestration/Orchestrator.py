"""
Orchestrator for DRP Pipeline.

Central loop: list_eligible_projects and run() only here. Resolves module
from MODULES registry, dynamically imports module classes by name, and calls run(drpid).
"""

import importlib
import logging
import pkgutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

from storage import Storage
from utils.Args import Args
from utils.Errors import (
    PipelineFatal,
    ProjectAbort,
    derive_error_status,
    is_error_status,
    record_crash,
    record_error,
)
from utils.Logger import Logger, _get_current_drpid
from utils.RunStatus import RunStatus
from utils.SoftStop import SoftStop


def _close_module(instance: Any) -> None:
    """Close a module that keeps a browser open across the projects in a batch."""
    close = getattr(instance, "close", None)
    if callable(close):
        close()


# Registry mapping module names to their class names and prerequisites
MODULES: Dict[str, Dict[str, Any]] = {
    "noop": {
        "prereq": None,
        "class_name": None,  # Handled directly in Orchestrator
    },
    "source": {
        "prereq": None,
        "class_name": "Sourcing",
    },
    "collect": {
        "prereq": "sourced",
        "class_name": "Collector",
    },
    "collect_adc_globus": {
        "prereq": "collected - external archive",
        "class_name": "AdcGlobusCollector",
    },
    "survey_adc_globus": {
        "prereq": "collected - external archive",
        "class_name": "AdcGlobusSurvey",
    },
    "collect_interactively": {
        "prereq": "sourced",
        "class_name": None,  # Handled directly: start Flask app with first eligible URL
    },
    "upload": {
        "prereq": "collected",
        "class_name": "DataLumosUploader",
    },
    "upload_large_files": {
        "prereq": "uploaded - large file",
        "class_name": "UploadLargeFiles",
    },
    "resume_download": {
        "prereq": "uploaded - large",
        "class_name": "ResumeDownload",
    },
    "resume_upload": {
        "prereq": "downloaded",
        "class_name": "ResumeUpload",
    },
    "publish": {
        "prereq": "uploaded",
        "class_name": "DataLumosPublisher",
    },
    "republish": {
        "prereq": "re-uploaded",
        "class_name": "DataLumosRepublisher",
    },
    "verify_upload": {
        "prereq": "updated_inventory",
        "class_name": "UploadVerifier",
    },
    "check_source": {
        "prereq": "updated_inventory",
        "class_name": "SourceCheck",
    },
    "clean_inprogress": {
        "prereq": None,
        "class_name": "CleanupInProgress",
    },
    "setup": {
        "prereq": None,
        "class_name": "Setup",
    },

}


# Modules registered in MODULES but omitted from SPA/CLI pick lists.
_UI_HIDDEN_MODULES = frozenset({
    "setup",
    "collect_adc_globus",
    "survey_adc_globus",
})


def list_pipeline_modules(*, include_noop: bool = False) -> list[str]:
    """
    Return module names for CLI and UI lists.

    Excludes ``noop`` unless requested, legacy ``*_sourcing`` aliases, legacy
    ``*_collector`` aliases (use ``source`` / ``collect`` with ``Args.source``),
    and modules in :data:`_UI_HIDDEN_MODULES`.
    ``collect_interactively`` is always listed.

    Args:
        include_noop: When True, include the ``noop`` module.

    Returns:
        Ordered module names from :data:`MODULES`.
    """
    names: list[str] = []
    for name in MODULES:
        if name == "noop" and not include_noop:
            continue
        if name in _UI_HIDDEN_MODULES:
            continue
        if name.endswith("_sourcing"):
            continue
        if name.endswith("_collector"):
            continue
        names.append(name)
    return names


def _find_module_class(class_name: str) -> type:
    """
    Dynamically find and import a module class by name.
    
    Searches the entire project tree from the root using pkgutil.walk_packages,
    looking for the class in any Python module.
    
    Args:
        class_name: Name of the class (e.g., "Sourcing", "SocrataCollector")
        
    Returns:
        The module class
        
    Raises:
        ImportError: If the class cannot be found or imported
    """
    # Get project root (directory containing main.py/orchestration)
    project_root = Path(__file__).parent.parent
    project_root_str = str(project_root)
    
    # Ensure project root is on sys.path for pkgutil
    was_on_path = project_root_str in sys.path
    if not was_on_path:
        sys.path.insert(0, project_root_str)
    
    try:
        # Walk through all packages and modules in the project
        for importer, modname, ispkg in pkgutil.walk_packages([project_root_str]):
            # Skip test modules
            if "test" in modname.lower():
                continue
            
            try:
                # Import the module
                module = importlib.import_module(modname)
                # Check if it has the class we're looking for
                if hasattr(module, class_name):
                    cls = getattr(module, class_name)
                    # Verify it's actually a class
                    if isinstance(cls, type):
                        return cls
            except (ImportError, AttributeError, TypeError):
                # Skip modules that can't be imported or don't have the class
                continue
    finally:
        # Clean up: remove from sys.path if we added it
        if not was_on_path and project_root_str in sys.path:
            sys.path.remove(project_root_str)
    
    record_crash(
        f"Could not find module class '{class_name}' in project tree."
    )


def _merge_project_lists(
    project_lists: list[list[Dict[str, Any]]],
    num_rows: Optional[int],
) -> list[Dict[str, Any]]:
    """
    Merge project lists, dedupe by DRPID, sort by DRPID, and apply a row limit.

    Args:
        project_lists: Lists of project row dicts to combine.
        num_rows: Max projects to return. None = no limit.

    Returns:
        Deduplicated projects ordered by DRPID ASC, truncated to num_rows.
    """
    seen: set[int] = set()
    projects: list[Dict[str, Any]] = []
    for project_list in project_lists:
        for proj in project_list:
            drpid = proj["DRPID"]
            if drpid not in seen:
                seen.add(drpid)
                projects.append(proj)
    projects.sort(key=lambda p: p["DRPID"])
    if num_rows is not None:
        projects = projects[:num_rows]
    return projects


def _projects_in_status_order(
    statuses: list[str],
    *,
    num_rows: Optional[int],
    start_row: Optional[int],
    start_drpid: Optional[int],
    retry: bool,
) -> list[Dict[str, Any]]:
    """
    List projects by status priority, DRPID order within each status.

    Earlier statuses are exhausted before the next status is considered.
    ``num_rows`` applies to the combined sequence.
    """
    projects: list[Dict[str, Any]] = []
    seen: set[int] = set()
    for status in statuses:
        remaining = None if num_rows is None else num_rows - len(projects)
        if remaining is not None and remaining <= 0:
            break
        batch = _list_by_base_status(
            status,
            num_rows=remaining,
            start_row=start_row,
            start_drpid=start_drpid,
            retry=retry,
        )
        for proj in batch:
            drpid = proj["DRPID"]
            if drpid in seen:
                continue
            seen.add(drpid)
            projects.append(proj)
    return projects


def _list_by_base_status(
    base_status: str,
    *,
    num_rows: Optional[int],
    start_row: Optional[int],
    start_drpid: Optional[int],
    retry: bool,
) -> list[Dict[str, Any]]:
    """
    List projects for a module prerequisite status.

    When ``retry`` is True, selects ``derive_error_status(base_status)`` and
    includes rows with a non-empty errors field. Each returned dict is tagged
    with ``_retry_base_status`` so the orchestrator can restore the base status
    before running the module.
    """
    lookup = derive_error_status(base_status) if retry else base_status
    if retry:
        projects = Storage.list_eligible_projects(
            lookup,
            num_rows,
            start_row,
            start_drpid,
            include_errored=True,
        )
        for proj in projects:
            proj["_retry_base_status"] = base_status
        return projects
    return Storage.list_eligible_projects(
        lookup, num_rows, start_row, start_drpid
    )


def _check_source_projects(
    *,
    num_rows: Optional[int],
    start_row: Optional[int],
    start_drpid: Optional[int],
    retry: bool,
    ids: Optional[list[int]],
) -> list[Dict[str, Any]]:
    """
    List projects for ``check_source``.

    Normal runs take ``updated_inventory`` and skip a row whose
    ``last_source_check`` is newer than ``--recheck-after-days``, unless
    ``--ids`` names it. ``--retry`` takes ``source_check-error`` and restores
    ``updated_inventory`` before the comparer runs.
    """
    from check_source.RecheckWindow import due_projects

    if retry:
        projects = Storage.list_eligible_projects(
            "source_check-error",
            num_rows,
            start_row,
            start_drpid,
            include_errored=True,
        )
        for project in projects:
            project["_retry_base_status"] = "updated_inventory"
        return projects
    projects = Storage.list_eligible_projects(
        "updated_inventory",
        None,
        start_row,
        start_drpid,
    )
    if not ids:
        projects = due_projects(projects)
        if num_rows is not None:
            projects = projects[:num_rows]
    return projects


def _filter_by_ids(
    projects: list[Dict[str, Any]],
    ids: Optional[list[int]],
) -> list[Dict[str, Any]]:
    """Keep only projects whose DRPID is in ``ids`` (no-op when ids is None)."""
    if not ids:
        return projects
    id_set = set(ids)
    return [proj for proj in projects if proj["DRPID"] in id_set]


def _prepare_retry_project(proj: Dict[str, Any]) -> None:
    """
    Restore base status before a --retry run so modules can advance status.

    Leaves the errors field intact until success (see ``_finalize_retry_project``).
    """
    base = proj.get("_retry_base_status")
    if not base:
        return
    drpid = proj["DRPID"]
    Storage.update_record(drpid, {"status": base})
    Logger.info(
        f"Orchestrator retry: DRPID={drpid} status reset {proj.get('status')!r} -> {base!r}"
    )


def _stamp_last_change(drpid: int) -> None:
    """Record the local time a module finished processing ``drpid``."""
    from storage.StorageSQLLite import local_timestamp

    Storage.update_record(drpid, {"last_change": local_timestamp()})


def _finalize_retry_project(drpid: int) -> None:
    """Clear the errors field after a successful --retry run."""
    if not bool(getattr(Args, "retry", False)):
        return
    record = Storage.get(drpid)
    if record is None:
        return
    if is_error_status(record.get("status")):
        return
    Storage.update_record(drpid, {"errors": None})
    Logger.info(f"Orchestrator retry: DRPID={drpid} succeeded; errors cleared")


def _stop_requested() -> bool:
    """Return True if the GUI requested stop (stop file exists)."""
    stop_file = getattr(Args, "stop_file", None)
    if not stop_file:
        return False
    path = Path(stop_file) if isinstance(stop_file, str) else stop_file
    return path.exists()


def _batch_stop_reason() -> Optional[str]:
    """Return a log line when the batch should not start another project."""
    if SoftStop.requested():
        return "Orchestrator stopping after the current project (Ctrl-C)"
    if _stop_requested():
        return "Orchestrator stopped by user (stop file)"
    return None


def _finish_if_stopping(executor: Optional[ThreadPoolExecutor] = None) -> bool:
    """
    Stop the batch when a stop file or soft Ctrl-C is set.

    Returns True when the caller should leave the project loop. Queued worker
    tasks are cancelled; a project already running is left to finish unless a
    second Ctrl-C raises ``KeyboardInterrupt``.
    """
    reason = _batch_stop_reason()
    if reason is None:
        return False
    Logger.info(reason)
    if executor is not None:
        executor.shutdown(wait=False, cancel_futures=True)
    return True


def _log_record_drpid(record: logging.LogRecord) -> Optional[int]:
    """
    Resolve the project DRPID associated with a log record.

    Prefers an explicit integer ``record.drpid``, then the thread-local
    current DRPID, then a formatted ``[123] `` string from ``_DrpidFilter``.
    """
    raw = getattr(record, "drpid", None)
    if isinstance(raw, int):
        return raw
    current = _get_current_drpid()
    if current is not None:
        return int(current)
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("[") and text.endswith("]"):
            inner = text[1:-1].strip()
            if inner.isdigit():
                return int(inner)
    return None


class _BatchLevelCounter(logging.Filter):
    """
    Count WARNING and ERROR log records during an orchestration batch.

    At most one error and one warning are counted per project DRPID so a
    single project with many failed files does not inflate the batch totals.
    Records with no project context are still counted individually.
    """

    def __init__(self) -> None:
        super().__init__()
        self.errors = 0
        self.warnings = 0
        self._error_drpids: set[int] = set()
        self._warning_drpids: set[int] = set()
        self._lock = threading.Lock()

    def filter(self, record: logging.LogRecord) -> bool:
        with self._lock:
            if record.levelno >= logging.ERROR:
                self._note_issue(record, self._error_drpids, "errors")
            elif record.levelno >= logging.WARNING:
                self._note_issue(record, self._warning_drpids, "warnings")
        return True

    def _note_issue(
        self,
        record: logging.LogRecord,
        seen: set[int],
        attr_name: str,
    ) -> None:
        """Increment the named counter at most once per project DRPID."""
        drpid = _log_record_drpid(record)
        if drpid is None:
            setattr(self, attr_name, getattr(self, attr_name) + 1)
            return
        if drpid in seen:
            return
        seen.add(drpid)
        setattr(self, attr_name, getattr(self, attr_name) + 1)


@dataclass
class _BatchStats:
    module: str
    counter: _BatchLevelCounter
    projects_completed: int = 0
    projects_changed: int = 0
    started_at: float = field(default_factory=time.perf_counter)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def note_project_finished(self) -> None:
        with self._lock:
            self.projects_completed += 1

    def note_project_changed(self) -> None:
        """Count one source-check project whose catalog differed."""
        with self._lock:
            self.projects_changed += 1

    def elapsed_seconds(self) -> float:
        """Wall time since this batch started."""
        return time.perf_counter() - self.started_at


def _format_duration(seconds: float) -> str:
    """
    Format a duration as whole minutes and seconds (no fractional seconds).

    Examples: ``12s``, ``2m 59s``, ``1h 1m 1s``.
    """
    total_secs = max(0, int(round(seconds)))
    if total_secs < 60:
        return f"{total_secs}s"
    minutes, secs = divmod(total_secs, 60)
    if minutes < 60:
        return f"{minutes}m {secs}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m {secs}s"


def _format_eta_duration(seconds: float) -> str:
    """
    Format remaining ETA as ``8h 37m`` (hours and minutes, no seconds).

    Under one hour: ``37m``.
    """
    total_secs = max(0, int(round(seconds)))
    hours, rem = divmod(total_secs, 3600)
    minutes = rem // 60
    if hours > 0:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _format_wall_clock(when: datetime, *, today: datetime | None = None) -> str:
    """
    Format a finish time as local 24h ``hhmm``, with ``mm-dd`` if not today.

    Examples: ``2340``, ``10-30 2340``.

    Args:
        when: Absolute finish time.
        today: Reference ``now`` for the date check (tests); defaults to local now.
    """
    reference = today or datetime.now()
    clock = when.strftime("%H%M")
    if when.date() == reference.date():
        return clock
    return f"{when.strftime('%m-%d')} {clock}"


def _progress_timing_suffix(
    completed: int,
    total: int,
    elapsed: float,
    *,
    now: datetime | None = None,
) -> str:
    """
    Build ``avg_per_project=... eta=...`` for progress logs.

    Average is wall-clock elapsed / completed (whole minutes/seconds).
    ETA is ``8h 37m (2340)``, or ``8h 37m (10-30 2340)`` if finish is not today.
    """
    if completed <= 0 or elapsed <= 0:
        return "avg_per_project=n/a eta=n/a"
    avg = elapsed / completed
    remaining = max(0, total - completed)
    eta_secs = avg * remaining
    reference = now or datetime.now()
    finish_at = reference + timedelta(seconds=eta_secs)
    return (
        f"avg_per_project={_format_duration(avg)} "
        f"eta={_format_eta_duration(eta_secs)} "
        f"({_format_wall_clock(finish_at, today=reference)})"
    )


def _log_orchestrator_progress(
    batch: _BatchStats,
    *,
    display_index: int,
    total: int,
) -> None:
    """Log batch progress with average time per project and ETA."""
    timing = _progress_timing_suffix(
        batch.projects_completed,
        total,
        batch.elapsed_seconds(),
    )
    progress_line = f"{display_index}/{total} projects {timing}"
    Logger.info(f"Orchestrator progress: {progress_line}")
    _run_status_safe(
        RunStatus.update_progress,
        progress_line,
        display_index=display_index,
        total=total,
        completed=batch.projects_completed,
        errors=batch.counter.errors,
        warnings=batch.counter.warnings,
        last_drpid=_get_current_drpid(),
    )


def _log_batch_summary(stats: _BatchStats, elapsed: float) -> None:
    completed = stats.projects_completed
    errors = stats.counter.errors
    warnings = stats.counter.warnings
    avg_str = _format_duration(elapsed / completed) if completed else "n/a"
    Logger.info(
        f"Orchestrator batch summary module={stats.module!r} "
        f"{_summary_counts(stats)} "
        f"elapsed={_format_duration(elapsed)} avg_per_project={avg_str}"
    )


def _summary_counts(stats: _BatchStats) -> str:
    """Return completed, errors, and warnings, plus changed for source check."""
    parts = [f"completed={stats.projects_completed}"]
    if stats.module == "check_source":
        parts.append(f"changed={stats.projects_changed}")
    parts.append(f"errors={stats.counter.errors}")
    parts.append(f"warnings={stats.counter.warnings}")
    return " ".join(parts)


def _note_check_source_change(module: str, drpid: int, batch: _BatchStats) -> None:
    """Count a source check whose project status is now source_changed."""
    if module != "check_source":
        return
    record = Storage.get(drpid) or {}
    if record.get("status") == "source_changed":
        batch.note_project_changed()


def _batch_finish_status(exc: BaseException | None) -> str:
    """Map batch exit to a RunStatus status string."""
    if SoftStop.requested():
        return "stopped"
    if exc is not None:
        return "failed"
    return "completed"


def _run_status_safe(method: Any, *args: Any, **kwargs: Any) -> None:
    """Call a RunStatus method; log and continue if the status file write fails."""
    try:
        method(*args, **kwargs)
    except OSError as exc:
        Logger.warning(f"RunStatus update failed (dashboard only): {exc}")


def _project_dashboard_outcome(drpid: int) -> str:
    """
    Classify a finished project for the dashboard scatter color.

    Returns:
        ``error``, ``warning``, or ``ok`` from Storage after the project run.
    """
    record = Storage.get(drpid) or {}
    if str(record.get("errors") or "").strip() or is_error_status(
        record.get("status")
    ):
        return "error"
    if str(record.get("warnings") or "").strip():
        return "warning"
    return "ok"


def _record_dashboard_project(drpid: int, duration_sec: float) -> None:
    """Append a per-project timing sample to the active RunStatus file."""
    _run_status_safe(
        RunStatus.record_project,
        drpid,
        duration_sec=duration_sec,
        outcome=_project_dashboard_outcome(drpid),
    )


def _dashboard_tracks_module(module: str) -> bool:
    """Return False for modules the dashboard should ignore (noop/test/interactive)."""
    return RunStatus.tracks_module(module)


@contextmanager
def _orchestration_batch(
    module: str,
    total: int = 0,
) -> Iterator[_BatchStats]:
    """
    Wrap a module batch: log summary and write RunStatus for the dashboard.

    Args:
        module: Module name for logs and status file.
        total: Number of projects in the batch (1 for single-shot modules).
    """
    counter = _BatchLevelCounter()
    Logger.get_logger().addFilter(counter)
    stats = _BatchStats(module=module, counter=counter)
    start = time.perf_counter()
    track = _dashboard_tracks_module(module)
    if track:
        _run_status_safe(RunStatus.start, module, total=total)
    caught: BaseException | None = None
    try:
        yield stats
    except BaseException as exc:
        caught = exc
        raise
    finally:
        Logger.get_logger().removeFilter(counter)
        _log_batch_summary(stats, time.perf_counter() - start)
        if track:
            finish_kwargs: dict[str, Any] = {
                "completed": stats.projects_completed,
                "errors": stats.counter.errors,
                "warnings": stats.counter.warnings,
                "status": _batch_finish_status(caught),
            }
            if stats.module == "check_source":
                finish_kwargs["changed"] = stats.projects_changed
            _run_status_safe(RunStatus.finish, **finish_kwargs)


class Orchestrator:
    """
    Runs a single module (sourcing, collectors, etc.) on projects.

    For modules with no prereq (sourcing): calls run(-1) once.
    For modules with prereq: list_eligible_projects(prereq, num_rows), then calls run(drpid) for each.
    """

    @classmethod
    def run(cls, module: str) -> None:
        """
        Run the named module. Dynamically loads the module class and calls run(drpid).

        Ctrl-C during a project batch finishes the current project and then
        stops. A second Ctrl-C interrupts immediately.

        Args:
            module: Module name (e.g. "source", "collect").

        Raises:
            ValueError: If module is not in MODULES.
            ImportError: If the module class cannot be imported.
            KeyboardInterrupt: If the operator interrupts the current project.
        """
        SoftStop.install()
        try:
            cls._execute(module)
        finally:
            SoftStop.restore()

    @classmethod
    def _execute(cls, module: str) -> None:
        """Run ``module`` with the soft-stop Ctrl-C handler already installed."""
        if module not in MODULES:
            valid = ", ".join(sorted(MODULES.keys()))
            raise ValueError(f"Unknown module {module!r}. Valid: {valid}")
        
        info = MODULES[module]
        prereq = info["prereq"]
        class_name = info["class_name"]
        if module == "republish" and bool(getattr(Args, "refresh", False)):
            class_name = "DataLumosRefreshRepublisher"
        
        # Initialize storage
        Storage.initialize(Args.storage_implementation, db_path=Path(Args.db_path))

        # Only sourcing may wipe the DB, and only when delete_all_db_entries is true in config and/or CLI
        # (default false — omit both and the database is left intact).
        if module == "source" and bool(Args.delete_all_db_entries):
            Logger.warning(
                "Deleting all database entries before sourcing (delete_all_db_entries in config and/or "
                "--delete-all-db-entries on command line)"
            )
            Storage.clear_all_records()
        
        num_rows: Optional[int] = Args.num_rows
        start_row: Optional[int] = Args.start_row
        start_drpid: Optional[int] = getattr(Args, "start_drpid", None)
        retry: bool = bool(getattr(Args, "retry", False))
        ids: Optional[list[int]] = getattr(Args, "ids", None)
        Logger.info(
            f"Orchestrator running module={module!r} num_rows={num_rows} "
            f"start_row={start_row} start_drpid={start_drpid} "
            f"retry={retry} ids={ids!r}"
        )
        
        # Handle noop directly
        if module == "noop":
            Logger.info(f"Orchestrator finished module={module!r}")
            return

        # Handle collect_interactively: set DB path and start Flask app (app loads first eligible from Storage)
        if module == "collect_interactively":
            from interactive_collector.api_projects import get_interactive_prereq
            from interactive_collector.dev_server import run_server

            prereq_status = get_interactive_prereq()
            Logger.info(
                "Starting interactive collector (open http://127.0.0.1:5000/) "
                "eligible_prereq=%r",
                prereq_status,
            )
            run_server()
            Logger.info(f"Orchestrator finished module={module!r}")
            return

        # Load and instantiate module class
        module_class = _find_module_class(class_name)
        module_instance = module_class()
        Logger.debug(f"Orchestrator loaded module class={class_name!r}")

        if prereq is None:
            with _orchestration_batch(module, total=1) as batch:
                module_instance.run(-1)
                batch.note_project_finished()
        else:
            # Modules with prereq: call run(drpid) for each eligible project
            list_kwargs = {
                "num_rows": None if ids else num_rows,
                "start_row": None if ids else start_row,
                "start_drpid": None if ids else start_drpid,
                "retry": retry,
            }
            if module == "publish":
                # Publisher also processes sheet-only statuses (no browser)
                from publisher.sheet_only_status import COLLECTOR_HOLD_PREFIXES

                hold_lists = [
                    Storage.list_eligible_projects_with_status_prefix(
                        prefix,
                        list_kwargs["num_rows"],
                        list_kwargs["start_row"],
                        list_kwargs["start_drpid"],
                        include_errored=retry,
                    )
                    for prefix in COLLECTOR_HOLD_PREFIXES
                ]
                from orchestration.refresh_republish_select import (
                    first_publish_projects,
                )

                publish_kwargs = {**list_kwargs, "num_rows": None}
                projects = _merge_project_lists(
                    [
                        first_publish_projects(
                            _list_by_base_status("uploaded", **publish_kwargs)
                        ),
                        _list_by_base_status("not_found", **list_kwargs),
                        _list_by_base_status("no_links", **list_kwargs),
                        _list_by_base_status("no dataset", **list_kwargs),
                        _list_by_base_status("gigantic upload", **list_kwargs),
                        _list_by_base_status("needs scripting", **list_kwargs),
                        *hold_lists,
                    ],
                    None if ids else num_rows,
                )
            elif module == "upload":
                projects = _projects_in_status_order(
                    [
                        "collected - xlarge",
                        "collected - xlarge - refresh",
                        "collected - large",
                        "collected - large - refresh",
                        "collected - large file",
                        "collected",
                        "collected - refresh",
                    ],
                    num_rows=None if ids else num_rows,
                    start_row=None if ids else start_row,
                    start_drpid=None if ids else start_drpid,
                    retry=retry,
                )
            elif module == "resume_download":
                projects = _projects_in_status_order(
                    ["uploaded - large", "resized"],
                    num_rows=None if ids else num_rows,
                    start_row=None if ids else start_row,
                    start_drpid=None if ids else start_drpid,
                    retry=retry,
                )
            elif module == "upload_large_files":
                from upload.UploadLargeFiles import is_eligible_for_upload_large_files

                # Always list without a row limit; apply num_rows after size filter.
                large_kwargs = {**list_kwargs, "num_rows": None}
                merged = _merge_project_lists(
                    [
                        _list_by_base_status("uploaded - large file", **large_kwargs),
                        _list_by_base_status("uploaded - expanded", **large_kwargs),
                    ],
                    None,
                )
                projects = [
                    proj for proj in merged
                    if is_eligible_for_upload_large_files(
                        {
                            **proj,
                            "status": proj.get("_retry_base_status")
                            or proj.get("status"),
                        }
                    )
                ]
                if not ids and num_rows is not None:
                    projects = projects[:num_rows]
            elif module == "check_source":
                projects = _check_source_projects(
                    num_rows=None if ids else num_rows,
                    start_row=None if ids else start_row,
                    start_drpid=None if ids else start_drpid,
                    retry=retry,
                    ids=ids,
                )
            elif module == "verify_upload":
                if retry:
                    projects = _list_by_base_status(
                        "updated_inventory", **list_kwargs
                    )
                else:
                    # Normal mode also retries previously failed verifications
                    projects = _merge_project_lists(
                        [
                            _list_by_base_status(
                                "updated_inventory",
                                num_rows=list_kwargs["num_rows"],
                                start_row=list_kwargs["start_row"],
                                start_drpid=list_kwargs["start_drpid"],
                                retry=False,
                            ),
                            Storage.list_eligible_projects(
                                "updated_inventory-error",
                                list_kwargs["num_rows"],
                                list_kwargs["start_row"],
                                list_kwargs["start_drpid"],
                                include_errored=True,
                            ),
                        ],
                        None if ids else num_rows,
                    )
            elif module == "collect_adc_globus":
                from collectors.AdcGlobusCollector import is_globus_external_archive

                # List without row limit; filter Globus then apply num_rows.
                globus_kwargs = {**list_kwargs, "num_rows": None}
                candidates = _list_by_base_status(
                    "collected - external archive", **globus_kwargs
                )
                projects = [
                    proj for proj in candidates if is_globus_external_archive(proj)
                ]
                projects.sort(key=lambda p: p["DRPID"])
                if not ids and num_rows is not None:
                    projects = projects[:num_rows]
            elif module == "survey_adc_globus":
                from collectors.AdcGlobusSurvey import is_globus_external_archive

                globus_kwargs = {**list_kwargs, "num_rows": None}
                candidates = _list_by_base_status(
                    "collected - external archive", **globus_kwargs
                )
                projects = [
                    proj for proj in candidates if is_globus_external_archive(proj)
                ]
                projects.sort(key=lambda p: p["DRPID"])
                if not ids and num_rows is not None:
                    projects = projects[:num_rows]
            elif module == "collect" and bool(getattr(Args, "refresh", False)):
                Logger.info(
                    "Orchestrator listing eligible projects prereq='source_changed' refresh=True"
                )
                projects = _list_by_base_status("source_changed", **list_kwargs)
            elif module == "republish" and bool(getattr(Args, "refresh", False)):
                from orchestration.refresh_republish_select import (
                    refresh_uploaded_projects,
                )

                Logger.info(
                    "Orchestrator listing eligible projects prereq='uploaded' refresh=True"
                )
                refresh_kwargs = {**list_kwargs, "num_rows": None}
                projects = refresh_uploaded_projects(
                    _list_by_base_status("uploaded", **refresh_kwargs)
                )
                if not ids and num_rows is not None:
                    projects = projects[:num_rows]
            else:
                Logger.info(
                    f"Orchestrator listing eligible projects prereq={prereq!r} retry={retry}"
                )
                projects = _list_by_base_status(prereq, **list_kwargs)

            projects = _filter_by_ids(projects, ids)
            Logger.info(f"Orchestrator module={module!r} eligible projects={len(projects)}")
            max_workers = Args.max_workers or 1
            max_workers = max(1, int(max_workers))

            with SoftStop.scope(), _orchestration_batch(
                module, total=len(projects)
            ) as batch:
                def run_one(proj: Dict[str, Any]) -> None:
                    drpid = proj["DRPID"]
                    source_url = proj.get("source_url", "")
                    Logger.set_current_drpid(drpid)
                    # Each thread gets its own module instance (and thus its own Playwright/browser)
                    instance = module_class()
                    project_finished = False
                    started = time.perf_counter()
                    try:
                        Logger.info(
                            f"Orchestrator starting project module={module!r} "
                            f"DRPID={drpid} source_url={source_url!r}"
                        )
                        if retry:
                            _prepare_retry_project(proj)
                        instance.run(drpid)
                        if retry:
                            _finalize_retry_project(drpid)
                        project_finished = True
                    except PipelineFatal:
                        raise
                    except ProjectAbort:
                        project_finished = True
                    except Exception as exc:
                        record_error(
                            drpid,
                            f"Orchestrator module={module!r} DRPID={drpid} exception: {exc}",
                        )
                        project_finished = True
                    finally:
                        if project_finished:
                            _stamp_last_change(drpid)
                            _record_dashboard_project(
                                drpid, time.perf_counter() - started
                            )
                            _note_check_source_change(module, drpid, batch)
                        batch.note_project_finished()
                        Logger.info(
                            f"Orchestrator finished project module={module!r} DRPID={drpid}"
                        )
                        Logger.clear_current_drpid()
                        _close_module(instance)

                n_projects = len(projects)
                if max_workers <= 1:
                    # Single-threaded: reuse one instance, then close its browser.
                    try:
                        for idx, proj in enumerate(projects, 1):
                            if _finish_if_stopping():
                                return
                            _log_orchestrator_progress(
                                batch, display_index=idx, total=n_projects
                            )
                            drpid = proj["DRPID"]
                            source_url = proj.get("source_url", "")
                            Logger.set_current_drpid(drpid)
                            project_finished = False
                            started = time.perf_counter()
                            try:
                                Logger.info(
                                    f"Orchestrator starting project module={module!r} "
                                    f"DRPID={drpid} ({idx}/{n_projects}) source_url={source_url!r}"
                                )
                                if retry:
                                    _prepare_retry_project(proj)
                                module_instance.run(drpid)
                                if retry:
                                    _finalize_retry_project(drpid)
                                project_finished = True
                            except (KeyboardInterrupt, PipelineFatal):
                                raise
                            except ProjectAbort:
                                project_finished = True
                            except Exception as exc:
                                record_error(
                                    drpid,
                                    f"Orchestrator module={module!r} DRPID={drpid} exception: {exc}",
                                )
                                project_finished = True
                            finally:
                                if project_finished:
                                    _stamp_last_change(drpid)
                                    _record_dashboard_project(
                                        drpid, time.perf_counter() - started
                                    )
                                    _note_check_source_change(module, drpid, batch)
                                    batch.note_project_finished()
                                    Logger.info(
                                        f"Orchestrator finished project module={module!r} "
                                        f"DRPID={drpid} ({idx}/{n_projects})"
                                    )
                                Logger.clear_current_drpid()
                    finally:
                        _close_module(module_instance)
                else:
                    Logger.info(f"Orchestrator running with max_workers={max_workers}")
                    with ThreadPoolExecutor(max_workers=max_workers) as executor:
                        futures = {executor.submit(run_one, proj): proj for proj in projects}
                        done = 0
                        try:
                            for future in as_completed(futures):
                                if _finish_if_stopping(executor):
                                    return
                                done += 1
                                if n_projects <= 20 or done % 10 == 0 or done == n_projects:
                                    _log_orchestrator_progress(
                                        batch, display_index=done, total=n_projects
                                    )
                                proj = futures[future]
                                try:
                                    future.result()
                                except PipelineFatal:
                                    raise
                                except ProjectAbort:
                                    pass
                                except Exception as exc:
                                    record_error(
                                        proj["DRPID"],
                                        f"Orchestrator module={module!r} worker exception: {exc}",
                                    )
                        except (KeyboardInterrupt, PipelineFatal):
                            executor.shutdown(wait=False, cancel_futures=True)
                            raise
            return
