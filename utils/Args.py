"""
Command line arguments and configuration with singleton pattern.

Provides a centralized configuration accessible via direct attribute access.
Supports both command line arguments and config file values.

Config File Format:
    JSON with global settings and optional per-source sections.

    The ``source`` key selects which entry under ``sources`` to apply.
    Source-specific values override globals with the same name.

    Example config.json:
    {
        "source": "adc",
        "gwda_your_name": "Your Name",
        "upload_headless": false,
        "google_credentials": "C:\\\\path\\\\to\\\\creds.json",
        "sources": {
            "adc": {
                "db_path": "adc.db",
                "base_output_dir": "C:\\\\DataRescue\\\\ADCData"
            },
            "usfs": {
                "db_path": "usfs.db",
                "base_output_dir": "C:\\\\DataRescue\\\\USFSData"
            },
            "ssa": {
                "db_path": "ssa.db",
                "base_output_dir": "C:\\\\DataRescue\\\\SSAData",
                "inventory_sheet_format": "baserow_batch",
                "baserow_contact": "mike@kraley.com",
                "default_metadata_available": false
            }
        }
    }

    Flat configs (no ``sources`` key) remain supported for backward compatibility.

Example usage:
    from utils.Args import Args
    
    # Initialize with optional config file
    Args.initialize()
    
    # Access configuration values as attributes
    log_level = Args.log_level  # From --log-level, config file, or defaults
    config_file = Args.config_file  # From --config or config file

Note: Priority order (highest to lowest):
    1. Command line arguments (from Typer), including ``--source`` which selects
       ``sources.<name>`` when the config file is loaded
    2. Config file values
    3. Default values (from defaults dict)
"""

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import typer


class ArgsMeta(type):
    """Metaclass to provide direct attribute access to config values."""
    
    def __getattr__(cls, name: str):
        """Provide attribute access to config values."""
        if not cls._initialized:
            raise RuntimeError("Args has not been initialized. Call Args.initialize() first.")
        
        # Check config dict (command line overrides already applied)
        if name in cls._config:
            return cls._config[name]
        
        raise AttributeError(f"Config item '{name}' not found")


class Args(metaclass=ArgsMeta):
    """Args class providing direct attribute access to configuration."""
    
    # Default values (lowest priority)
    _defaults: Dict[str, Any] = {
        "module": None,       # Set from positional argument; None if not provided
        "config_file": None,  # Set from --config when provided
        "log_level": "INFO",
        "log_color": True,  # Set True with --log-color to color severity in terminal (only when TTY)
        "sourcing_url_column": "URL",
        "sourcing_url_prefix": "https://catalog.data.gov/",  # Only source rows whose URL starts with this prefix
        "sourcing_fetch_timeout": 15,  # Seconds per URL when checking availability in sourcing; reduces delay from slow catalog.data.gov pages
        "sourcing_mode": "unclaimed",  # Row filter: unclaimed (default), completed (Download Location filled), all
        "adc_request_delay": 0.1,  # Seconds between Figshare API calls during ADC sourcing
        "bts_request_delay": 0.1,  # Seconds between ROSA P catalog page fetches during BTS sourcing
        "ssa_request_delay": 0.1,  # Seconds between GSA Catalog API pages during SSA sourcing
        "datagov_request_delay": None,  # Seconds between Data.gov catalog pages (falls back to ssa_request_delay)
        "gsa_api_key": None,  # api.data.gov key for Data.gov catalog sourcing (GSA Catalog API)
        "org_slug": None,  # Data.gov organization slug override (e.g. epa, ssa)
        "ferc_api_key": None,  # data.ferc.gov key for FERC catalog sourcing and collection
        "ferc_request_delay": 0.1,  # Seconds between FERC data-API pages during collection
        "nps_collection_id": 9688,  # IRMA Collection of IMD Programs
        "nps_program_id": 2310251,  # IRMA Program to source (APHN); 0 = all programs
        "nps_request_delay": 0.1,  # Seconds between IRMA API calls during NPS sourcing
        "nps_request_timeout": 45,  # Seconds per IRMA HTTP request
        # When True, BTS collector peeks inside zip archives for member extensions.
        # Default False: report only top-level uploaded / catalog-listed extensions.
        "bts_scan_zip_extensions": False,
        # Globus supplemental collector (collect_adc_globus)
        "globus_client_id": None,  # Native app client ID from Globus developers console
        "globus_refresh_token": None,  # OAuth refresh token with transfer scopes
        "globus_destination_endpoint_id": None,  # Globus Connect Personal collection UUID
        "globus_destination_base_path": "/~/",  # Base path on GCP mapped to base_output_dir
        "globus_transfer_poll_timeout_sec": 3600,
        "globus_survey_resurvey": False,  # Re-run survey_adc_globus when inventory line exists
        "num_rows": None,  # None = unlimited; batch limit for orchestration
        # upload_large_files cap for uploaded - large file. None = 25GB.
        # Bare number is gigabytes; "40GB" is also accepted.
        "max_project_size": None,
        "start_row": None,  # If set, skip first (start_row - 1) rows (1-origin); used when listing from DB
        "start_drpid": None,  # If set, only projects with DRPID >= start_drpid (overrides start_row when set)
        "retry": False,  # If True, select prereq-error statuses and ignore errors field
        "recheck_after_days": 30,  # check_source skips a newer last_source_check; 0 checks every row
        "refresh": False,  # collect downloads only the files a source check marked changed
        "ids": None,  # Optional list[int] of DRPIDs from --ids (ranges allowed)
        # clean_inprogress: DRPIDs whose DataLumos deposits must not be deleted
        "keep_ids": None,
        "db_path": 'drp_pipeline.db',
        "storage_implementation": "StorageSQLLite",
        "base_output_dir": r"C:\Documents\DataRescue\DRPData",
        "delete_all_db_entries": False,
        "max_workers": 1,  # Parallel projects when > 1 (e.g. collect); 1 = sequential
        "usfs_metadata_only": False,  # USFS: harvest metadata/PDFs only; skip publication downloads; keep folder
        # collect_interactively: load collected - external archive instead of sourced
        "interactive_external_archive": False,
        "download_timeout_ms": 30 * 60 * 1000,  # 30 min for large datasets; increase for 10GB+
        "use_url_download": True,  # Get URL from Playwright then download with requests (progress/resume)
        "socrata_app_token": None,  # Optional; set in config for direct Socrata API download (avoids 403)
        # Upload module settings
        "datalumos_username": None,  # Required for upload; set in config file
        "datalumos_password": None,  # Required for upload; set in config file
        "upload_headless": False,  # Run browser in headless mode for upload
        "upload_timeout": 60000,  # Default timeout in ms for upload operations
        # When True, upload creates the project and fills metadata in the browser form.
        "upload_via_ui": False,
        # Browser viewport; when upload_record_video_dir is set, record_video_size matches this
        "upload_viewport_width": 1920,
        "upload_viewport_height": 1080,
        # When set (directory path), Playwright saves a WebM per page when the context closes (upload/publisher/cleanup)
        "upload_record_video_dir": None,
        # GWDA nomination (during publish; gwda_your_name required in config)
        "gwda_your_name": "",
        "gwda_institution": "Data Rescue Project",
        "gwda_email": None,  # Set in config.json (not the per-source DataLumos login)
        # Sourcing + Publisher: Google Sheet (same sheet used for candidate URLs and inventory updates)
        "google_sheet_id": None,  # Google Sheet ID from URL; set in config for sourcing and/or publisher
        "google_credentials": None,  # Path to service account JSON; required for publisher sheet updates
        "google_sheet_name": "CDC",  # Worksheet/tab name (sourcing CSV tab and publisher updates)
        "inventory_sheet_format": "data_inventories",  # data_inventories | baserow_batch
        "baserow_maintainers": "DRP,DL",  # Baserow Maintainers column on successful publish
        "baserow_contact": None,  # Baserow Contact column (email); falls back to google_username
        "default_metadata_available": True,  # yes | no | check_files (metadata, table_info, dictionary, or data dictionary)
        # PEM file path: optional; use behind TLS inspection when Google API fails SSL verify
        "ssl_ca_bundle": None,
        "google_username": "mkraley",  # Value for "Claimed" column
        "stop_file": None,  # When set (e.g. via env DRP_STOP_FILE), orchestrator checks this path each iteration and exits if file exists

        # Pipeline chat (SPA + MCP 1)
        # Prefer config.json over env vars for credentials.
        "pipeline_chat_openai_api_key": None,
        "pipeline_chat_openai_model": "gpt-4o-mini",
    }
    
    _config: Dict[str, Any] = {}
    _initialized: bool = False
    _app: Optional[typer.Typer] = None
    _parsed_args: Dict[str, Any] = {}

    @classmethod
    def _default_config_path(cls) -> Path:
        """
        Return the config file path for initialization.

        During pytest, ``DRP_PYTEST_CONFIG`` points at an isolated config so tests
        do not read the repo ``config.json`` or write under real output folders.
        """
        pytest_config = os.environ.get("DRP_PYTEST_CONFIG")
        if pytest_config:
            return Path(pytest_config)
        return Path("./config.json")

    @classmethod
    def reset_for_tests(cls) -> None:
        """Reset initialization state so the next ``initialize()`` reloads config (tests only)."""
        cls._initialized = False
        cls._config = {}
        cls._parsed_args = {}

    @classmethod
    def initialize(cls, config_file: Optional[Path] = None) -> None:
        """
        Initialize configuration from defaults, config file, and command line args.
        
        Priority order (highest to lowest):
            1. Command line arguments (including ``--source`` for source selection)
            2. Config file values
            3. Default values
        
        Args:
            config_file: Optional path to config file. If None, uses --config from command line or no config file.
        """
        if cls._initialized:
            return
        
        # Start with defaults (lowest priority)
        cls._config = dict(cls._defaults)
        
        # Parse command line arguments first to get config file path if not provided
        parsed_args = cls._parse_command_line()
        
        # Load config file if provided (middle priority - overrides defaults)
        # Default to "./config.json" if not explicitly provided
        config_path = config_file or parsed_args.get("config")
        if config_path is None:
            config_path = cls._default_config_path()
        
        if config_path:
            if not isinstance(config_path, Path):
                config_path = Path(config_path)
            if config_path.exists():
                # --source must apply during layer resolve so sources.<name> merges correctly
                cls._load_config_file(
                    config_path,
                    source_override=parsed_args.get("source"),
                )
            else:
                # Warn if config file not found, but continue without it
                print(f"Warning: Config file '{config_path}' not found. Using defaults and command line arguments only.",
                      file=sys.stderr)
        
        # Apply command line arguments (highest priority - overrides config file and defaults)
        cls._apply_command_line_args(parsed_args)
        cls._validate_selection_args()

        # config_file: same as config (--config) for code that reads Args.config_file (stored as str)
        if "config" in cls._config and cls._config["config"] is not None:
            cls._config["config_file"] = str(cls._config["config"])

        # stop_file from environment (set by API when running pipeline from GUI so orchestrator can check for stop request)
        if os.environ.get("DRP_STOP_FILE"):
            cls._config["stop_file"] = os.environ["DRP_STOP_FILE"]

        cls._initialized = True

    @classmethod
    def initialize_from_config(
        cls,
        config_path: Optional[Path] = None,
        source: Optional[str] = None,
    ) -> None:
        """
        Initialize from defaults and config file only (no CLI parsing).
        Use when the app is run without the Typer CLI (e.g. Flask, pytest).

        Args:
            config_path: Optional path to config JSON.
            source: Optional source name overriding the config file ``source``
                key (selects ``sources.<name>``).
        """
        if cls._initialized:
            return
        cls._config = dict(cls._defaults)
        if config_path is None:
            config_path = cls._default_config_path()
        if not isinstance(config_path, Path):
            config_path = Path(config_path)
        if config_path.exists():
            cls._load_config_file(config_path, source_override=source)
        elif source:
            cls._config["source"] = source
        if os.environ.get("DRP_STOP_FILE"):
            cls._config["stop_file"] = os.environ["DRP_STOP_FILE"]
        cls._initialized = True

    @classmethod
    def _parse_command_line(cls) -> Dict[str, Any]:
        """
        Parse command line arguments using Typer.
        
        Returns:
            Dictionary of parsed command line arguments
        """
        # Store parsed values in a dict that can be accessed from the callback
        parsed_values: Dict[str, Any] = {}
        
        def callback(
            ctx: typer.Context,
            module: Optional[str] = typer.Argument(None, help="Module to run: setup, noop, source, collect, collect_interactively, upload, publish, republish, clean_inprogress, help"),
            config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to configuration file (JSON format). Default: ./config.json"),
            source: Optional[str] = typer.Option(
                None,
                "--source",
                help="Override config source key (selects sources.<name> in config.json)",
            ),
            log_level: Optional[str] = typer.Option(None, "--log-level", "-l", help="Set the logging level", case_sensitive=False),
            num_rows: Optional[int] = typer.Option(None, "--num-rows", "-n", help="Max projects or candidate URLs per batch; None = unlimited"),
            start_row: Optional[int] = typer.Option(None, "--start-row", help="Start at this 1-origin row (all rows, ORDER BY DRPID); skip earlier rows"),
            start: Optional[int] = typer.Option(
                None,
                "--start",
                "--start-drpid",
                help="Only process projects with DRPID >= this value",
            ),
            ids: Optional[str] = typer.Option(
                None,
                "--ids",
                help="Comma-delimited DRPIDs to process (ranges allowed, e.g. 5,7,10-12). "
                "Incompatible with -n/--num-rows and --start",
            ),
            keep_ids: Optional[str] = typer.Option(
                None,
                "--keep-ids",
                help="clean_inprogress: comma-delimited DRPIDs whose DataLumos "
                "deposits must not be deleted even when still In Progress "
                "(ranges allowed, e.g. 1346,1400-1402)",
            ),
            retry: bool = typer.Option(
                False,
                "--retry",
                help="Process projects in <prereq>-error status (ignore errors field); "
                "clear errors on success",
            ),
            recheck_after_days: Optional[int] = typer.Option(
                None,
                "--recheck-after-days",
                help="check_source: skip a project checked more recently than this "
                "many days. 0 checks every eligible project. Default 30.",
            ),
            db_path: Optional[Path] = typer.Option(None, "--db-path", help="Path to SQLite database file"),
            storage: Optional[str] = typer.Option(None, "--storage", help="Storage implementation (e.g. StorageSQLLite)"),
            delete_all_db_entries: bool = typer.Option(
                False,
                "--delete-all-db-entries",
                help="For sourcing only: delete all database entries before proceeding. "
                "May also be set via delete_all_db_entries in config.json; default is false.",
            ),
            max_workers: Optional[int] = typer.Option(None, "--max-workers", "-w", help="Max concurrent projects for modules with prereq (e.g. collect). Default 1 = sequential."),
            download_timeout_ms: Optional[int] = typer.Option(None, "--download-timeout-ms", help="Download timeout in milliseconds (default 30 min). Use for large datasets."),
            no_use_url_download: bool = typer.Option(False, "--no-use-url-download", help="Use Playwright save_as instead of capturing URL and downloading with requests (no progress/resume)."),
            log_color: bool = typer.Option(False, "--log-color", help="Color the log severity in terminal (DEBUG=gray, WARNING=orange, ERROR=red, exception=purple). Only applies when stdout is a TTY."),
            sourcing_mode: Optional[str] = typer.Option(None, "--sourcing-mode", help="Row filter for sourcing: unclaimed (default), completed (Download Location filled), all"),
            usfs_metadata_only: bool = typer.Option(
                False,
                "--usfs-metadata-only",
                help="USFS collector: update metadata and page PDFs only; skip publication file downloads and preserve the output folder",
            ),
            refresh: bool = typer.Option(
                False,
                "--refresh",
                help="collect: select source_changed and download only added or "
                "changed files for any source. USFS also reprints the three page "
                "PDFs. Success is collected - refresh, collected - large - refresh, "
                "or collected - xlarge - refresh. republish: select uploaded rows "
                "that have refresh_collect_date and publish the next DataLumos "
                "version.",
            ),
            external_archive: bool = typer.Option(
                False,
                "--external-archive",
                help="collect_interactively: load projects with status "
                "'collected - external archive' instead of 'sourced'",
            ),
            max_project_size: Optional[str] = typer.Option(
                None,
                "--max-project-size",
                help="upload_large_files: largest projects.file_size to accept for "
                "uploaded - large file (default 25GB). A bare number is gigabytes, "
                "for example 40 or 40GB. uploaded - expanded is not capped.",
            ),
            ui_upload: bool = typer.Option(
                False,
                "--ui-upload",
                help="Create the DataLumos project and fill metadata through the "
                "browser form. The default posts them through the deposit API. "
                "File upload still uses the project page.",
            ),
        ) -> None:
            """Callback to capture Typer parsed values."""
            parsed_values["module"] = module
            if config is not None:
                parsed_values["config"] = config
            if source is not None:
                parsed_values["source"] = source.strip()
            if log_level is not None:
                parsed_values["log_level"] = log_level.upper()
            if num_rows is not None:
                parsed_values["num_rows"] = num_rows
            if start_row is not None:
                parsed_values["start_row"] = start_row
            if start is not None:
                parsed_values["start_drpid"] = start
            if ids is not None:
                from utils.drpid_list import parse_drpid_ids

                parsed_values["ids"] = parse_drpid_ids(ids)
            if keep_ids is not None:
                from utils.drpid_list import parse_drpid_ids

                parsed_values["keep_ids"] = parse_drpid_ids(
                    keep_ids, flag="--keep-ids"
                )
            if retry:
                parsed_values["retry"] = True
            if refresh:
                parsed_values["refresh"] = True
            if recheck_after_days is not None:
                parsed_values["recheck_after_days"] = recheck_after_days
            if db_path is not None:
                parsed_values["db_path"] = db_path
            if storage is not None:
                parsed_values["storage_implementation"] = storage
            if delete_all_db_entries:
                parsed_values["delete_all_db_entries"] = True
            if max_workers is not None:
                parsed_values["max_workers"] = max_workers
            if download_timeout_ms is not None:
                parsed_values["download_timeout_ms"] = download_timeout_ms
            if no_use_url_download:
                parsed_values["use_url_download"] = False
            if log_color:
                parsed_values["log_color"] = True
            if sourcing_mode is not None:
                parsed_values["sourcing_mode"] = sourcing_mode
            if usfs_metadata_only:
                parsed_values["usfs_metadata_only"] = True
            if external_archive:
                parsed_values["interactive_external_archive"] = True
            if max_project_size is not None:
                text = max_project_size.strip()
                from upload.UploadLargeFiles import parse_max_project_size

                try:
                    parse_max_project_size(text)
                except ValueError as exc:
                    raise typer.BadParameter(str(exc)) from exc
                parsed_values["max_project_size"] = text
            if ui_upload:
                parsed_values["upload_via_ui"] = True

        # Use a single @app.command() so the first positional (module) is not treated as a
        # subcommand. A Group would require the first token to match a subcommand.
        app = typer.Typer(help="DRP Pipeline - Modular data collection and upload pipeline")
        app.command()(callback)

        # Parse args. With a single Command (no Group), pass args without program name so
        # the first positional (module) is parsed correctly.
        try:
            app(sys.argv[1:], standalone_mode=False)
        except SystemExit:
            raise  # --help/--version: let SystemExit propagate so the process exits

        # If --help was used, the callback is never invoked and module is missing; exit cleanly.
        if "module" not in parsed_values:
            sys.exit(0)

        return parsed_values

    @classmethod
    def _resolve_config_layers(
        cls,
        config_file_data: Dict[str, Any],
        source_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Flatten hierarchical config: globals plus the selected source section.

        Top-level keys (except ``sources``) are global. When ``source`` names an
        entry in ``sources``, that section's values override globals.

        Args:
            config_file_data: Raw JSON object from the config file.
            source_override: Optional ``source`` name from ``--source`` that
                replaces the config file's ``source`` key before merging.

        Returns:
            Flat key-value config ready to merge into ``_config``.

        Raises:
            ValueError: If ``source`` is set but missing from ``sources``, or a
                source section is not an object.
        """
        flat: Dict[str, Any] = {
            key: value for key, value in config_file_data.items() if key != "sources"
        }
        if source_override:
            flat["source"] = source_override

        sources = config_file_data.get("sources")
        if not isinstance(sources, dict):
            return flat

        source_name = flat.get("source")
        if not source_name:
            return flat

        source_section = sources.get(source_name)
        if source_section is None:
            available = ", ".join(sorted(str(name) for name in sources))
            raise ValueError(
                f"Config source '{source_name}' not found in sources. "
                f"Available: {available}"
            )
        if not isinstance(source_section, dict):
            raise ValueError(
                f"Config sources.{source_name} must be an object, "
                f"got {type(source_section).__name__}"
            )
        flat.update(source_section)
        return flat

    @classmethod
    def _load_config_file(
        cls,
        config_path: Path,
        source_override: Optional[str] = None,
    ) -> None:
        """
        Load configuration from JSON file and merge into config.
        
        Args:
            config_path: Path to the JSON config file
            source_override: Optional ``source`` name overriding the file value
                when resolving ``sources.<name>``.
        """
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config_file_data = json.load(f)
                if not isinstance(config_file_data, dict):
                    raise ValueError(
                        f"Config file '{config_path}' must contain a JSON object"
                    )
                cls._config.update(
                    cls._resolve_config_layers(
                        config_file_data,
                        source_override=source_override,
                    )
                )
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON in config file '{config_path}': {e}")
        except ValueError:
            raise
        except Exception as e:
            raise IOError(f"Error reading config file '{config_path}': {e}")

    @classmethod
    def _apply_command_line_args(cls, parsed_args: Dict[str, Any]) -> None:
        """
        Apply command line argument values to config, overriding file values and defaults.
        
        Args:
            parsed_args: Dictionary of parsed command line arguments from Typer
        """
        # Store parsed args for get_args() method
        cls._parsed_args = parsed_args
      
        # Merge command line args into config (overriding config file and defaults)
        # Only include values that were actually provided (not None)
        for key, value in parsed_args.items():
            if value is not None:
                cls._config[key] = value

    @classmethod
    def _validate_selection_args(cls) -> None:
        """
        Reject incompatible project-selection CLI options.

        ``--ids`` cannot be combined with ``-n``/``--num-rows`` or ``--start``.
        """
        ids = cls._config.get("ids")
        if not ids:
            return
        conflicts: list[str] = []
        if cls._config.get("num_rows") is not None:
            conflicts.append("-n/--num-rows")
        if cls._config.get("start_drpid") is not None:
            conflicts.append("--start")
        if conflicts:
            raise ValueError(
                f"--ids is incompatible with {', '.join(conflicts)}"
            )

    @classmethod
    def get_args(cls) -> Dict[str, Any]:
        """
        Get the parsed command line arguments.
        
        Returns:
            Dictionary containing all command line arguments that were provided
        """
        if not cls._initialized:
            raise RuntimeError("Args has not been initialized. Call Args.initialize() first.")
        return cls._parsed_args.copy()

    @classmethod
    def get_config(cls) -> Dict[str, Any]:
        """
        Get the full configuration dictionary.
        
        Returns:
            Dictionary containing all configuration values
        """
        if not cls._initialized:
            raise RuntimeError("Args has not been initialized. Call Args.initialize() first.")
        return cls._config.copy()
