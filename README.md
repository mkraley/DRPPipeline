# DRP Pipeline

A modular pipeline for collecting data from various sources (e.g., government websites) and uploading to repositories such as DataLumos.

- **[Setup](docs/Setup.md)** — Prerequisites and installation  
- **[Usage](docs/Usage.md)** — Parameters, SPA, command line, database  
- **[Status](docs/Status.md)** — Project status values, meanings, and transitions  
- **[DataLumos deposit API](docs/DataLumosDepositApi.md)** — Deposit calls used for upload, publish, and draft delete  

## Overview

The DRP Pipeline is a Python-based data collection and processing system that:

- **Sources** candidate URLs from inventory spreadsheets (e.g. Data_Inventories)
- **Collects** datasets and metadata from web sources (e.g., government web sites)
- **Tracks** project status and progress in a SQLite database
- **Uploads** to repositories (e.g., DataLumos)
- **Publishes** projects, i.e., final committment in the repository
- **Updates** the original inventory spreadsheet

Projects move through a series of modules in order; each module updates status so the next can process eligible projects.
In some cases, we have multiple implementations of a particular module. This allows us to support different source and destination formats.
See **[Status](docs/Status.md)** for every status value, what it means, and how projects transition between them.

## Terminology

-  source URL/file - a file which is the gateway to a set of information, typically an entry in a data repository index
-  project - all the work done on behalf of a single source url - named after a datalumos project
-  drpid - a numeric identifier for a project. Unique for a given database
-  asset - an individual file, e.g., dataset, PDF file. Projects usually have more than one file
-  metadata - information not contained in a file - often represents information extracted from a landing page
-  module - a stage in the pipeline that does a specific function, such as collection or uploading
-  batch - a set of projects run through a specific module

## Architecture

The code is broken up into a set of modules, each of which performs a step of the pipeline. There can be multiple modules for a given function, e.g. separate collectors for source websites that have different formatting.

The work of the pipeline is coordinated amongst the modules via a SQLite database. Each project row stores `next_step`, the module that should run next (`?` when that is unclear), and `last_change`, the local time a module last processed that project. The list of potential source URLs are obtained by the **source** module. The  e.g. metadata and files, is then **collected**. The metadata itself is stored in the database; files are kept on local disk in a folder pointed to by a field in the database. Project contents are then **uploaded** to the repository. Folder metadata is filled after ZIP import. When all is complete, the project is **published** and the original source spreadsheet is **updated**.

Not all modules need to be used. For example, data can be collected by other means, a spreadsheet that contains the structure can then be imported into a sqllite database and then uploaded and published.

## Project directory structure

```
DRPPipeline/
├── collectors/             # Data collection (e.g., SocrataCollector, CmsGovCollector)
├── cleanup_inprogress/     # Delete DataLumos projects in Deposit In Progress
├── debug/                  # Debug scripts
├── docs/                   # Setup, Usage, Google Sheets setup
├── interactive_collector/  # Flask app, SPA frontend, Chrome extension
│   └── extension/          # Chrome extension (Save as PDF, metadata preload, PDF-to-project)
├── duplicate_checking/     # Duplicate detection (e.g., DataLumos search)
├── mcp_server/             # MCP 1: pipeline orchestration tools
├── mcp_collector_dev/      # MCP 2: collector development tools
├── orchestration/          # Orchestrator and module protocol
├── publisher/              # DataLumos publish and optional Google Sheet update
├── sourcing/               # Source URL discovery and project creation
├── storage/                # Database storage (SQLite)
├── upload/                 # DataLumos upload (browser automation)
├── utils/                  # Args, Logger, file/URL utilities
├── main.py                 # Entry point
└── requirements.txt        # Dependencies
```

## Modules

| Module | Purpose |
|--------|--------|
| **source** | Sources candidate URLs into the DB (spreadsheet, ADC Figshare API, BTS ROSA P, Data.gov orgs via shared GSA Catalog client — SSA and EPA — EPA2 from the EDG Clip and Ship hub, AQS from the AirData pre-generated download page, NPS IRMA DataStore, or FERC data catalog; selected by `source` in config). AQS creates one project per table column and skips files listed as 0 KB. |
| **collect** | Collects sourced projects into local folders (Socrata, catalog.data.gov, CMS, USFS, ADC, BTS, SSA, EPA, EPA2 Clip and Ship, NPS IRMA, FERC, etc.; selected by `source` in config). SSA and EPA share the Data.gov catalog collector. EPA2 follows View Full Details when that button is present, prints that page after expanding Load more and down arrows and choosing Table over Chart, and also prints a View All Metadata link when the page has one. A later collect keeps export files already saved. Saved extensions follow the generated file, so a KML stays `.kml` and a feature collection stays `.json` even when Hub labels that download `.txt`. Feature layers and standalone tables are both downloaded. A GeoPackage is stored as `{layer}_gpkg.zip`. SQLite exports are not requested. It then downloads the service JSON and any Hub exports still missing. Deferred exports still count in the file count and file size, and the status notes end with how many files and bytes remain. An unsupported Hub format is stored as a project warning. A missing export is stored as a project warning until a later collect saves that file. The summary keeps the opening snippet paragraph plus the description's first section, and the time range runs from the published date through the latest layer data-updated date. The FERC collector also infers keywords, time range, data types, and geographic coverage. Electric Quarterly Report CSV zips are sourced as seven year-range projects, each under 25 GiB, with ``python scripts/source_eqr_projects.py``. `collect --refresh` selects `source_changed` instead of `sourced` for every source. It downloads only files the source check marked added or changed, writes `Update History.txt` back, copies the new catalog metadata into the database, stores the collect date, updates `num_files` and `file_size` for archived copies, the dated folder, and `Update History.txt`, and sets `collected - refresh` without changing `datalumos_id`, `published_url`, or `download_date`. Files the catalog dropped stay counted. A changed set over 1 GiB sets `collected - large - refresh`; 25 GiB or an unknown size sets `collected - xlarge - refresh`. USFS also reprints the three page PDFs; EPA and SSA reprint `catalog_page.pdf`. A source still supplies its own downloader. `upload` then posts that folder to the existing DataLumos project, moves each replaced file into `YYYYMMDD_UpdateHistory`, saves a changed title unless it was edited by hand, and stamps collection notes with `(Updated YYYY-MM-DD)`. A large or xlarge refresh continues through `resume_download` and `resume_upload`. |
| **collect_interactively** | Flask app for manual collection: browse URLs, save PDFs, update metadata. Under active development; not managed by the orchestration MCP. |
| **upload** | Uploads collected data to DataLumos. Project creation and metadata use the deposit API. The browser stays open for the batch, signs in again when a deposit call is rejected or the browser lands on the login page, reuses that token and its cookies for the next command in the same terminal, retries a failed sign-in on the same project up to 3 times, and later projects reuse the deposit token from the first open. Files are posted to the same deposit calls the Upload button makes (`/uploadRawFile`, or `/uploadZipFile` when the folder has subfolders), four at a time, without opening the project page. A Cloudflare check on the deposit host is retried from the DataLumos workspace page, which is opened when the browser is not already there. A file DataLumos already has is skipped with a warning, and the remaining files are uploaded. On a refresh, upload creates `YYYYMMDD_UpdateHistory`, moves each replaced file into that folder, uploads the new copy at the top level, and puts `Update History.txt` in the folder. A changed title is saved on the project header unless that title was edited by hand, and collection notes keep the download date and add `(Updated YYYY-MM-DD)`. Raw SQLite and GeoPackage files are not uploaded; their zipped exports are. An agency, investigator, or time period already on the project is not added again. `--ui-upload` keeps the browser form and the project-page file modal. The on-disk file count is checked against `num_files` before the project is created. |
| **publish** | Publishes on DataLumos through the deposit API (`viewStorage`, then `viewVersions`, then `POST /publish`) and updates the source inventory. A project that already has a public version is not published again. Uploaded rows with `refresh_collect_date` are left for `republish --refresh`. Only one publish process writes the Google Sheet at a time. The public view URL is opened in the browser and must show the published project before the project is marked published. The browser stays open for the login token, reuses that token for the rest of the batch, signs in again when a deposit call is rejected or the browser lands on the login page, reuses that token and its cookies for the next command in the same terminal, and retries that project once. A different terminal keeps its own session. |
| **republish** | `republish` re-publishes `re-uploaded` projects after missing-file repair, with version title `added missing file` and the V2 URL. `republish --refresh` selects `uploaded` rows that have `refresh_collect_date`, publishes the next DataLumos version, and sets the version title to that version and the collect date, for example `V2 2026-12-24`. It updates `published_url` and the inventory sheet, then sets `updated_inventory`. |
| **check_source** | Compares `updated_inventory` projects with the live catalog. The module is generic; comparers exist for USFS and the Data.gov sources (EPA, SSA). The Data.gov comparer reads the catalog page over HTTP and probes each data file with a Chrome-impersonated request (no browser, no download). It compares title, summary, keywords, and time period, and matches files by the name the collector writes. Pages the collector prints to PDF are named from the page title, so they are not compared and are never reported as deleted. A link whose URL has no file extension and whose server returns no Content-Type is not reported as added; it is listed under "Links not checked" in `Update History.txt`. A file named in a "Skipped download (>1GB) … download manually" status note that is not on DataLumos is treated as pending manual work and is not reported as added or changed. A difference sets `source_changed` and appends a `Changes in Vx` section to `Update History.txt` in the usual project folder. A missing catalog page sets `source_unavailable`. Unchanged projects stay `updated_inventory`, record `last_source_check`, and refresh `source_snapshot`. They do not write a `source_changes` row or a project folder. `--recheck-after-days` (default 30, `0` checks every row) skips a recent check unless `--ids` names the project. |
| **clean_inprogress** | Standalone utility that deletes DataLumos workspace projects in “Deposit In Progress” state (no DB writes). Pass `--keep-ids` with DRPIDs to leave those deposits alone. |
| **noop** | No-op; useful for testing. |

Each module (except `noop` and `clean_inprogress`) advances project `status` so the next module can run on eligible projects. See [Usage](docs/Usage.md) for how to run them and how the database is used.

To start a new source (SQLite database, download folder, config section, and a new tab on the shared inventory spreadsheet), run `python scripts/start_new_source.py nrc`. The new tab copies the header row from `Baserow Batch Import Template (please download)`. The DataLumos login is left for you to create.

AQS collection (`python main.py collect --source aqs`) saves each column's yearly zips, copies `AirData FileFormats.pdf` from the AQS output folder into the project, saves the PM2.5 advisory when that column links it, and saves `file_list.csv` on the site and monitor project. A column whose zips are all 0 KB is not sourced. Downloads stop at the 1 GiB budget; the rest are recorded for a later large-file upload.

Daily NRC event-notification PDFs for one month, a year, or a year range: `python scripts/collect_event_notifications.py --year 2024` or `--year 1999 --through 2026`. A finished year is written to `{year}.zip` in the project folder. See [Usage](docs/Usage.md).

## MCP Servers

The pipeline exposes two [Model Context Protocol](https://modelcontextprotocol.io/) servers that allow Claude (and other MCP-compatible clients) to drive the pipeline without writing code. Both are registered in `.mcp.json`.

### MCP 1 — Pipeline Orchestration (`mcp_server/`)

The primary interface for running and monitoring the pipeline. Tools:

- **Query:** `get_pipeline_stats`, `list_projects`, `get_project`
- **Execution:** `run_module` (dry-run by default)
- **Write:** `update_project`, `clear_errors`, `set_project_status`, `delete_project`
- **Verification:** `verify_module_run`, `check_project_files`

All write tools default to `dry_run=True`. See [MCP.md](MCP.md) for the full design.

### MCP 2 — Collector Development (`mcp_collector_dev/`)

Tools for adding support for a new data source: inspecting a site, scaffolding a collector class, registering it with the Orchestrator, and running a test against a single project.

## Implementation details

- **Module protocol** — Modules implement `run(drpid: int)` and use the shared **Storage** singleton to read/update project data. Sourcing runs once with `drpid=-1`; others are invoked per eligible project.
- **Orchestrator** — Resolves the requested module by name, loads its class, and runs it (once for no-prereq modules, or over the list of eligible projects for prereq-based modules). Uses `Args` for config and `num_rows` for batch limits.
- **Storage** — SQLite-backed singleton; exposes `initialize`, `create_record`, `get`, `update_record`, `append_to_field`, `list_eligible_projects`, etc.

See [Usage](docs/Usage.md) for database fields and eligibility rules.

## Interactive Collector 

Most modules run as batch processes. The Interactive collector is the exception. 
The interactive collector allows the user to freely navigatge among source pages to choose the appropriate metadata, web pages, and datasets to save for later uploading. By taking advantage of a Chrome extension, the user can interact with the pipeline while browsing. One additional advantage is that by using a user controlled browser, we can handle most "are you a human" challenges as well as any required login credentials.

### Running the SPA

1. **Backend:** `flask run`. For **long pipeline runs from the main page** (e.g. upload, publisher) with `flask run --debug`, use **`--no-reload`** so the dev reloader does not restart mid-stream (`net::ERR_CONNECTION_RESET` in the browser). See [Usage § SPA](docs/Usage.md#3-spa-usage).
2. **Frontend (dev):** `cd interactive_collector/frontend && npm run dev` — Vite proxies `/api` to Flask.
3. **Production:** Build with `npm run build`, then Flask serves the built app at `/collector/`.

### SPA Implementation

- **Backend:** `interactive_collector/api.py` — Blueprint with `/api/projects/*`, `POST /api/projects/add` (new project from a source URL; then load + same flow as Copy & Open), `/api/projects/load`, `/api/scoreboard`, `/api/save`, `/api/download-file`, `POST /api/download-batch/preview|start|control` (batch data-file downloads with rate limiting and pause/resume), `/api/pipeline/*`, `/api/proxy`, `/api/extension/save-pdf`, `/api/metadata-from-page`, `/api/downloads-watcher/*`, plus `/api/chat/query` and `/api/chat/confirm` for pipeline chat.
- **Frontend:** `interactive_collector/frontend/` — Vite + React + Zustand. Link clicks are intercepted via postMessage; pages load via API and update the Linked pane without reload.
- **Pipeline chat orchestration:** top-level `pipeline_chat/` package handles planner, allowlisted execution, confirmation tokens, and audit logging. Mutating actions are proposal-first and require explicit confirmation before execution.

### Chrome extension

The **DRP Collector** Chrome extension (`interactive_collector/extension/`) allows the user to freely browse source files and interactively decide which metadata, pages, and files to include in the collection for later uploading. See [Interactive collector](docs/Setup.md#Interactive collector)

- **Manifest:** Manifest V3; permissions include `storage`, `debugger` (for browser print-to-PDF), `tabs`, `contextMenus`; host access for localhost and `*.data.gov` (and all URLs for the content script).
- **Content script** (`content.js`): Injected into all pages. On the launcher page (`/extension/launcher?drpid=…&url=…`), stores `drpid`, `collectorBase`, and `sourcePageUrl`, then redirects to the target URL. On other pages, if the watcher is active, shows a **Save as PDF** button; runs metadata preload (e.g. for data.cms.gov) and sends it to `/api/metadata-from-page`; intercepts clicks on PDF links and sends those URLs to the background so the PDF can be fetched and posted to the project.
- **Background** (`background.js`): Service worker. Handles messages: watcher status/stop, save PDF (blob or print-to-PDF via debugger API), metadata-from-page POST, and fetch-PDF-to-project (for direct PDF URLs). Adds context menu items: **Save this PDF to DRP project** (current tab) and **Save linked PDF to DRP project** (right-click on a link). Fetches PDFs from URLs and POSTs them to `/api/extension/save-pdf`.
- **Page script** (`page.js`): Injected into the page context for PDF generation: expands “Show more”, accordions, etc., then uses html2pdf/jsPDF or triggers Chrome’s print-to-PDF. Fires custom events so the content script can coordinate.

The extension calls the Flask backend at the collector origin (e.g. `http://localhost:5000`) for save-pdf, metadata-from-page, and downloads-watcher status/stop. See [Setup](docs/Setup.md#browser-extension-optional) for loading the extension and [Usage](docs/Usage.md) for the Copy & Open workflow.

## Development

- **Tests:** `python -m pytest` or `python -m unittest discover -p "test_*.py"`
- **New module:** Implement a class with `run(drpid: int)`, register it in `orchestration/Orchestrator.py` under `MODULES`, and add the module to the `module` argument in `Args`. The orchestrator discovers the class by name. See `.cursorrules` and existing modules for style (type hints, docstrings, one class per file, tests).
- **Code style:** PEP 8, type hints, unit tests; defaults in `Args._defaults`.

## Troubleshooting

- **ImportError (module class not found):** Ensure the class name matches the `MODULES` entry and the module is in the project tree (not only in tests).
- **Database:** Ensure `db_path` is writable; projects with non-empty `errors` are not eligible for later modules.
- **Playwright:** Run `playwright install`; use `upload_headless: false` in config for visible browser debugging.

For full configuration and command-line options, see [Usage](docs/Usage.md).

## Credits

Almost all of the code was written by Cursor

The original implementation for much of the uploader was done by @chiara using selenium. 

## License

[Add license information here]

## Contributing

[Add contributing guidelines here]
