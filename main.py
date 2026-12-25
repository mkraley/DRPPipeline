"""
DRP Pipeline - Main entry point.

A modular pipeline for collecting data from various sources, e.g. government websites
and uploading to various repositories, e.g. DataLumos.
"""

import os
import sys
import warnings

import click

from utils.Args import Args
from utils.Logger import Logger


_HELP_TEXT = """\
DRP Pipeline — modular data collection and upload pipeline

USAGE
  python main.py <module> [options]

MODULES
  setup                 Check/create config.json and google-credentials.json (start here)
  source                Source candidate URLs into the database (implementation from config source)
  collect               Collect sourced projects (implementation from config source)
  collect_interactively Browser-assisted collector for sites that block automation
                        (use --external-archive for collected - external archive projects)
  upload                Upload collected datasets to DataLumos
                        (deposit API for the project and metadata; --ui-upload
                        keeps the browser form)
  upload_large_files    Legacy download/upload for uploaded - large file (default <25GB)
  resume_download       Download deferred files (uploaded - large, or resized)
  resume_upload         Upload files added by resume_download (status downloaded)
  publish               Update the Google Sheet with DataLumos links
  republish             Re-publish projects after missing-file repair (status re-uploaded)
                        (--refresh publishes the next version of uploaded refresh rows)
  verify_upload         Verify uploaded file counts/sizes against DataLumos view pages
  check_source          Compare published projects with their catalog pages
                        (USFS first; --recheck-after-days, default 30)
  clean_inprogress      Reset stuck in-progress records
  noop                  No-op (useful for testing config)
  help                  Show this help message

COMMON OPTIONS
  -c, --config PATH       Config file (default: ./config.json)
  --source NAME           Override config source (selects sources.<name>)
  -n, --num-rows INT      Max projects per batch
  --start INT             Only process projects with DRPID >= this value
  --ids LIST              Comma-delimited DRPIDs (ranges ok, e.g. 5,7,10-12);
                          incompatible with -n and --start
  --keep-ids LIST         clean_inprogress: DRPIDs whose DataLumos deposits
                          must not be deleted (ranges ok)
  --retry                 Process <prereq>-error projects (ignore errors field);
                          clear errors on success
  -l, --log-level LEVEL   DEBUG, INFO, WARNING, ERROR (default: INFO)
  --log-color             Colorize log severity in terminal
  Ctrl-C                  Finish the current project, then stop the batch.
                          Press Ctrl-C again to stop immediately.
  --delete-all-db-entries  For sourcing only: wipe the SQLite DB before run (or set delete_all_db_entries in config; default off)

USFS COLLECTOR
  --usfs-metadata-only    Metadata and page PDFs only; skip publication downloads; keep output folder
  --refresh               collect: source_changed projects only. Downloads added or
                          changed files for any source, copies the new catalog
                          metadata, stores the collect date, and updates file
                          count and size. USFS also reprints the three page
                          PDFs; EPA and SSA reprint catalog_page.pdf.
                          Success is collected - refresh, or
                          collected - large - refresh / collected - xlarge - refresh
                          when the changed files exceed the usual size budget.
                          republish: uploaded rows with refresh_collect_date.
                          Publishes the next version with a title such as
                          V2 2026-12-24.

UPLOAD
  --ui-upload             Create the project and fill metadata in the browser form.
                          Default posts them through the deposit API. Files still
                          upload from the project page.

INTERACTIVE COLLECTOR
  --external-archive      Load projects with status collected - external archive (default: sourced)

FIRST TIME?
  Run setup to create your configuration files and verify everything works:

    python main.py setup

  For full documentation:
    docs/Setup.md         Installation and configuration
    docs/Usage.md         All usage options

CHAT INTERFACE (recommended)
  The pipeline ships with an MCP server that lets Claude drive the pipeline
  interactively — inspecting state, running modules with dry-run previews,
  fixing errors, and verifying results — without memorizing command-line flags.

  See docs/Usage.md §1 "MCP Orchestration" for setup instructions.
"""


def print_help() -> None:
    print(_HELP_TEXT)


def setup() -> None:
    """
    Initialize the application: configuration and logging.

    Note: Args must be initialized before Logger since Logger configuration
    comes from Args. Args uses print() for warnings, not Logger, so this order is safe.
    """
    # Initialize configuration (handles command line args and config file)
    Args.initialize()

    # Initialize logger using config (Args already initialized above)
    log_level = Args.log_level
    log_color = getattr(Args, "log_color", False)
    Logger.initialize(log_level=log_level, log_color=log_color)

    Logger.info("DRP Pipeline starting...")
    Logger.debug(f"Python version: {sys.version}")

    # Log configuration info
    if Args.config_file:
        Logger.info(f"Using config file: {Args.config_file}")
    if getattr(Args, "source", None):
        Logger.info(f"Using source: {Args.source}")
    Logger.info(f"Log level: {log_level}")


def main() -> None:
    """Main entry point for the DRP Pipeline application."""
    setup()

    module = Args.module

    if module is None:
        print_help()
        sys.stdout.flush()
        print("Error: missing required argument MODULE.", file=sys.stderr)
        sys.exit(1)

    if module == "help":
        print_help()
        return

    from orchestration import Orchestrator

    Orchestrator.run(module)


def _report_keyboard_interrupt() -> None:
    """
    Log a short Ctrl-C notice without a traceback.

    Batch summary (if a run was in progress) is already printed by the
    orchestrator's ``_orchestration_batch`` finally block before this runs.
    """
    message = "^C pressed — stopping pipeline"
    try:
        if getattr(Logger, "_initialized", False):
            Logger.info(message)
            return
    except Exception:
        pass
    print(message, file=sys.stderr)


def _silence_shutdown_noise() -> None:
    """Suppress asyncio/Playwright teardown spam after Ctrl-C."""
    try:
        import logging

        logging.getLogger("asyncio").setLevel(logging.CRITICAL)
    except Exception:
        pass
    warnings.filterwarnings("ignore", message=".*coroutine.*never awaited.*")
    warnings.filterwarnings("ignore", category=ResourceWarning)


def _exit_after_keyboard_interrupt() -> None:
    """
    Log ^C, flush logs, and exit immediately.

    Uses ``os._exit`` so Playwright/asyncio destructors cannot print pending-task
    errors after the summary and ^C notice.
    """
    _report_keyboard_interrupt()
    _silence_shutdown_noise()
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    os._exit(130)


def entrypoint() -> None:
    """
    Process CLI entry with clean Ctrl-C handling.

    On KeyboardInterrupt, the orchestrator batch summary (if any) has already
    been logged; this prints a short ^C notice and exits with status 130.
    """
    try:
        main()
    except SystemExit:
        raise  # Preserve exit code from --help etc.
    except click.ClickException as e:
        print(e.format_message(), file=sys.stderr)
        sys.exit(e.exit_code)
    except KeyboardInterrupt:
        _exit_after_keyboard_interrupt()


if __name__ == "__main__":
    entrypoint()
