# DRP Pipeline — Usage

This document describes how to use the pipeline. For installation, see [Setup](Setup.md). For every project `status` value and how modules advance between them, see [Status](Status.md).

There are three ways to run the pipeline: the **MCP orchestration server** (AI-assisted, recommended), the **SPA GUI** (interactive collector and pipeline controls), and the **command line** (per-module invocation).

---

## 1. MCP Orchestration (recommended)

The pipeline ships with an MCP server (`mcp_server/server.py`) that lets Claude drive the pipeline interactively — inspecting state, running modules with dry-run previews, fixing errors, and verifying results — without writing code or memorizing command-line flags.

### Setup

The server is registered automatically for Claude Code via `.mcp.json`. For Claude Desktop, add to `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "drp-pipeline": {
      "command": "/path/to/DRPPipeline/.venv/bin/python",
      "args": ["/path/to/DRPPipeline/mcp_server/server.py"]
    }
  }
}
```

### Available tools

| Tool | Category | Description |
|------|----------|-------------|
| `get_pipeline_stats` | Query | Total counts by status, error counts, db path |
| `list_projects` | Query | Filter by status and/or has_errors; paginated |
| `get_project` | Query | Full record for a single DRPID |
| `run_module` | Execution | Run any module; `dry_run=True` previews eligible projects |
| `update_project` | Write | Update metadata fields; returns a diff |
| `clear_errors` | Write | Clear errors so a project becomes eligible again |
| `set_project_status` | Write | Manually set status (e.g. roll back to `sourced`) |
| `delete_project` | Write | Remove a record (does not delete files) |
| `verify_module_run` | Verification | Check how many projects reached expected status |
| `check_project_files` | Verification | List files in a project's output folder |

All write tools and `run_module` default to `dry_run=True`. See [MCP.md](../MCP.md) for the full design and safety model.

### Typical session

```
1. get_pipeline_stats          → see overall state
2. list_projects(has_errors=True) → find stuck projects
3. get_project(drpid=5)        → inspect a specific project
4. clear_errors(drpid=5)       → make it eligible again
5. set_project_status(drpid=5, status="sourced") → roll back for re-collection
6. run_module("collect", dry_run=True)  → preview eligible projects
7. run_module("collect", dry_run=False) → execute
8. verify_module_run("collect")         → confirm results
```

### Worked example: recovery operations (conversational)

This example shows the natural-language prompts a recovery engineer might type to Claude, and what Claude would do in response. No knowledge of tool names or parameters is required.

> **"How's the pipeline looking?"**

Claude calls `get_pipeline_stats` and replies: *"You have 11 projects total. 8 are collected and ready to upload, 1 has been uploaded, and 2 are stuck with errors."*

> **"What's wrong with the ones that have errors?"**

Claude calls `list_projects(has_errors=True)` then `get_project` on each, and replies: *"Both errors are in the CMS collector — DRPIDs 5 and 8. The collector couldn't find an API slug for their source URLs. This often means the CMS site restructured that path."*

> **"Clear the errors on both and roll them back so they get re-tried."**

Claude calls `clear_errors` and `set_project_status` (dry run first, showing what will change), confirms with you, then applies both changes. *"Done. DRPIDs 5 and 8 are back to 'sourced' with no errors and will be picked up on the next collector run."*

> **"Show me what the next upload batch would look like before we run it."**

Claude calls `run_module("upload", dry_run=True, num_rows=5)` and replies: *"The next upload batch would process 5 projects: Skilled Nursing Facility Change of Ownership, Federally Qualified Health Center Enrollments, and 3 others. Want me to run it?"*

> **"Yes, go ahead with those 5."**

Claude calls `run_module("upload", dry_run=False, num_rows=5)`, waits for completion, then calls `verify_module_run("upload")` and reports: *"Upload finished. 5 projects advanced to 'uploaded', no new errors."*

---

### Worked example: recovery operations (tool-level)

The following shows the underlying tool calls and exact outputs for the same scenario above.

**Step 1 — Check overall state**

```
get_pipeline_stats()
```
```
Database: drp_pipeline.db
Total projects: 11
With errors:    2
With warnings:  0

By status:
  collected: 8
  error: 2
  uploaded: 1
```

**Step 2 — Find stuck projects**

```
list_projects(has_errors=True)
```
```
Showing 2 of 2 matching projects (offset=0):

  DRPID=5  status='error' [ERRORS]  'https://data.cms.gov/medicare-shared-savings-program/...'
  DRPID=8  status='error' [ERRORS]  'https://data.cms.gov/provider-compliance/cost-report/...'
```

**Step 3 — Inspect one project**

```
get_project(drpid=5)
```
```
Project DRPID=5:
  DRPID: 5
  status: 'error'
  errors: 'Slug API returned nothing for path: /medicare-shared-savings-program/...'
  source_url: 'https://data.cms.gov/medicare-shared-savings-program/...'
  office: 'CMS'
```

**Step 4 — Preview clearing the error (dry run)**

```
clear_errors(drpid=5, dry_run=True)
```
```
[DRY RUN] clear_errors(DRPID=5):
  Current errors: 'Slug API returned nothing for path: /medicare-shared-savings-program/...'
  Status: 'error'

Run with dry_run=False to clear.
```

**Step 5 — Preview what upload would run (dry run)**

```
run_module("upload", dry_run=True, num_rows=5)
```
```
[DRY RUN] run_module('upload')
  prereq status: 'collected'
  output status: 'uploaded'
  Eligible projects (status='collected', no errors): 5
  num_rows limit: 5

  DRPID=1  'Skilled Nursing Facility Change of Ownership - Owner Information'
  DRPID=2  'Federally Qualified Health Center Enrollments'
  DRPID=3  'Federally Qualified Health Center All Owners'
  DRPID=4  'Medicare Geographic Variation - by Hospital Referral Region'
  DRPID=6  'Home Infusion Therapy Providers'

Run with dry_run=False to execute.
```

**Step 6 — Verify results after a collection run**

```
verify_module_run("collect")
```
```
=== verify_module_run('collect') ===
Expected output status: 'collected'
Projects at 'collected': 8
Projects with errors:   2

Sample errors (up to 5):

  DRPID=5:
    Slug API returned nothing for path: /medicare-shared-savings-program/...

  DRPID=8:
    Slug API returned nothing for path: /provider-compliance/cost-report/...
```

### Worked example: sourcing new projects (conversational)

This example shows how a recovery engineer would use natural language to pull new candidate URLs from the Google Sheet into the pipeline.

> **"How many new datasets could we pull from the CMS sheet?"**

Claude calls `preview_sourcing(num_rows=None)` and replies: *"The CMS sheet has 48 unclaimed rows matching the data.cms.gov prefix. I can see the full list — want me to show you a sample before running?"*

> **"Show me the first 5, then run sourcing to add the next batch."**

Claude calls `preview_sourcing(num_rows=5)` and shows 5 URLs from the sheet, then calls `run_module("source", dry_run=True, num_rows=15)` to confirm the configured sheet and mode, then asks for confirmation.

> **"Looks good, go ahead."**

Claude calls `run_module("source", dry_run=False, num_rows=15)`, waits for completion, then calls `verify_module_run("source")` and `get_pipeline_stats()` and reports: *"Sourcing complete. 5 new projects added (DRPIDs 12–16), 10 skipped as duplicates already in the database. Pipeline now has 16 projects total, 5 ready to collect."*

---

### Worked example: sourcing new projects (tool-level)

The following shows the exact tool calls and outputs for the same scenario above.

**Step 1 — Preview what the sheet would yield**

```
preview_sourcing(num_rows=5)
```
```
preview_sourcing — sheet: 'CMS', mode: 'unclaimed'
URL prefix filter: https://data.cms.gov/
Sheet rows scanned: 50  |  Matching: 5  |  Skipped: 45

  https://data.cms.gov/provider-characteristics/hospitals-and-other-facilities/skilled-nursing-facility-change-of-ownership-owner-information  [CMS]
  https://data.cms.gov/provider-characteristics/hospitals-and-other-facilities/federally-qualified-health-center-enrollments  [CMS]
  https://data.cms.gov/provider-characteristics/hospitals-and-other-facilities/federally-qualified-health-center-all-owners  [CMS]
  https://data.cms.gov/summary-statistics-on-use-and-payments/medicare-geographic-comparisons/medicare-geographic-variation-by-hospital-referral-region  [CMS]
  https://data.cms.gov/medicare-shared-savings-program/county-level-aggregate-expenditure-and-risk-score-data-on-assignable-beneficiaries  [CMS]
  ... (showing first 5; pass num_rows=None for all)

Note: URL availability and DB deduplication are not checked here.
Run run_module('source', dry_run=False) to execute.
```

**Step 2 — Confirm sourcing configuration (dry run)**

```
run_module("source", dry_run=True, num_rows=15)
```
```
[DRY RUN] run_module('source')
  prereq status: None
  output status: 'sourced'
  Sourcing reads from a Google Sheet and creates DB records.
  Sheet:        1fpNctIesSYc2giu0aHduYLBxVYqlsMMMVhKIPVtY7P0
  Tab:          CMS
  URL column:   URL
  URL prefix:   https://data.cms.gov/
  Mode:         unclaimed
  Limit:        15 rows

  Use preview_sourcing() to see which sheet rows would be pulled
  without creating any DB records.

Run with dry_run=False to execute.
```

**Step 3 — Run sourcing**

```
run_module("source", dry_run=False, num_rows=15)
```
```
=== run_module('source') ===
Exit code: 0

── stdout ──
2026-03-17 - INFO - Storage initialized: drp_pipeline.db
2026-03-17 - INFO - Orchestrator running module='source' num_rows=15
2026-03-17 - ERROR - Duplicate source URL already in storage, skipping (no row created): ...  [×10]
2026-03-17 - INFO - Sourcing: checking availability for 5 URLs (max_workers=1, timeout=15s)
2026-03-17 - INFO - Sourcing complete: 5 good (sourcing) (DRPIDs: 12-16),
                    10 dupe_in_storage (skipped, no row), 0 not_found, 0 errors
```

**Step 4 — Verify results**

```
verify_module_run("source")
```
```
=== verify_module_run('source') ===
Expected output status: 'sourced'
Projects at 'sourced': 5
Projects with errors:   2
```

**Step 5 — Check overall state**

```
get_pipeline_stats()
```
```
Database: drp_pipeline.db
Total projects: 16
With errors:    2
With warnings:  0

By status:
  collected: 8
  sourced: 5
  error: 2
  uploaded: 1
```

**Step 6 — Inspect the new projects**

```
list_projects(status="sourced")
```
```
Showing 5 of 5 matching projects (offset=0):

  DRPID=12  status='sourced'  'https://data.cms.gov/quality-of-care/deficit-reduction-act-...'
  DRPID=13  status='sourced'  'https://data.cms.gov/summary-statistics-on-use-and-payments/...'
  DRPID=14  status='sourced'  'https://data.cms.gov/cms-innovation-center-programs/end-stage-...'
  DRPID=15  status='sourced'  'https://data.cms.gov/cms-innovation-center-programs/end-stage-...'
  DRPID=16  status='sourced'  'https://data.cms.gov/summary-statistics-on-use-and-payments/...'
```

These projects are now ready to be processed by `collect`.

---

## 2. Parameters

Configuration is resolved from (in order of priority, highest first):

1. **Command line arguments**
2. **Config file** (JSON, default `./config.json` if it exists)
3. **Default values**

If the config file does not exist, a warning is shown but the pipeline continues with defaults and command-line values.

### Parameter reference

| Parameter | CLI | Config | Default | Description |
|-----------|-----|--------|---------|-------------|
| `module` | required (positional) | — | — | Module to run: `noop`, `source`, `collect`, `collect_interactively`, `upload`, `publish`, `check_source`, `clean_inprogress` |
| `config` / `-c` | yes | — | `./config.json` | Path to configuration file |
| `log_level` / `-l` | yes | `log_level` | `INFO` | Logging level: `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `log_color` | yes (`--log-color`) | — | `false` | Color log severity in terminal (only when stdout is TTY) |
| `num_rows` / `-n` | yes | `num_rows` | `null` (unlimited) | Max projects or candidate URLs per batch |
| `start_row` | yes | `start_row` | `null` | 1-origin row to start at (skip earlier rows when listing from DB) |
| `start_drpid` | yes | `start_drpid` | `null` | Only process projects with DRPID ≥ this value |
| `db_path` | yes | `db_path` | `drp_pipeline.db` | Path to SQLite database file |
| `storage` | yes | — | `StorageSQLLite` | Storage implementation |
| `delete_all_db_entries` | yes (`--delete-all-db-entries`) | yes | `false` | **Sourcing only:** when true (CLI or config), clears the DB before sourcing. Ignored for all other modules. If neither CLI nor config sets it, the DB is not cleared. |
| `max_workers` / `-w` | yes | — | `1` | Max concurrent projects for modules that support it |
| `download_timeout_ms` | yes | — | `1800000` (30 min) | Download timeout in milliseconds |
| `no_use_url_download` | yes | — | `false` | Use Playwright save_as instead of URL + requests (no progress/resume) |
| `sourcing_url_column` | — | yes | `URL` | Column name for candidate URLs in sourcing sheet |
| `sourcing_url_prefix` | — | yes | `https://catalog.data.gov/` | Only source rows whose URL starts with this prefix; set to `""` for no filtering |
| `sourcing_fetch_timeout` | — | yes | `15` | Seconds per URL when checking availability in sourcing |
| `sourcing_mode` | yes (`--sourcing-mode`) | yes | `unclaimed` | Row filter: `unclaimed` (Claimed and Download Location empty), `completed` (Download Location filled), `all` (any row with a URL) |
| `base_output_dir` | — | yes | `C:\Documents\DataRescue\DRPData` | Base directory for collected files |
| `datalumos_username` | — | yes (required for upload) | — | DataLumos login email |
| `datalumos_password` | — | yes (required for upload) | — | DataLumos password |
| `upload_headless` | — | yes | `false` | Run browser in headless mode for upload. When false, the DataLumos window is minimized and minimized again after each navigation |
| `upload_timeout` | — | yes | `60000` | Timeout in ms for upload operations |
| `upload_via_ui` | yes (`--ui-upload`) | yes | `false` | Create the DataLumos project and fill metadata in the browser form. The default posts them through the deposit API. File upload still uses the project page either way. |
| `socrata_app_token` | — | yes | — | Optional Socrata API token (avoids 403 on direct download) |
| `gsa_api_key` | — | yes | — | api.data.gov key for SSA catalog sourcing (GSA Catalog API). Get a free key at https://api.data.gov/signup/ |
| `ferc_api_key` | — | yes | — | API key for FERC catalog sourcing and collection (`https://api.data.ferc.gov`). Sign up at https://data.ferc.gov/developer/gettingstarted/sign-up-form/ |
| `ferc_request_delay` | — | yes | `0.1` | Seconds between FERC data-API pages while collecting a dataset |
| `ssa_request_delay` | — | yes | `0.1` | Seconds between GSA Catalog API pages during SSA sourcing |
| `nps_collection_id` | — | yes | `9688` | IRMA Collection of Inventory and Monitoring Division Programs |
| `nps_program_id` | — | yes | `2310251` | IRMA Program to source (APHN). Set to `0` to source every Program in the Collection |
| `nps_request_delay` | — | yes | `0.1` | Seconds between IRMA API calls during NPS sourcing |
| `nps_request_timeout` | — | yes | `45` | Seconds per IRMA HTTP request |
| `gwda_your_name` | — | yes (required for GWDA) | `""` | Name for GWDA nomination during publish (nominates URLs to U.S. Gov Web & Data Archive) |
| `gwda_institution` | — | yes | `Data Rescue Project` | Institution for GWDA |
| `gwda_email` | — | yes | — | Email for GWDA; set in config (not the per-source DataLumos login) |
| `google_sheet_id` | — | yes (required for sourcing) | — | Google Sheet ID from URL |
| `google_credentials` | — | yes | — | Path to service account JSON (for sheet updates) |
| `google_sheet_name` | — | yes | `CDC` | Worksheet/tab name |
| `inventory_sheet_format` | — | yes | `data_inventories` | Sheet column layout: `data_inventories` (shared inventory tabs) or `baserow_batch` (Baserow batch import template) |
| `baserow_maintainers` | — | yes | `DRP,DL` | Maintainers column value when `inventory_sheet_format` is `baserow_batch` |
| `baserow_contact` | — | yes | — | Contact column email for `baserow_batch` (falls back to `google_username`) |
| `default_metadata_available` | — | yes | `true` | Publish writes Metadata available: `yes` when true, `no` when false, or inspect the project folder when `check_files` (yes if any file name contains `metadata`, `table_info`, `dictionary`, or `data dictionary` with or without the space, ignoring `project_metadata.json` and `product_metadata.json`) |
| `google_username` | — | yes | `mkraley` | Value for "Claimed" column in inventory |

When `inventory_sheet_format` is `baserow_batch`, **File extensions** are written uppercase and comma-separated (no spaces). **Title for Datasets table** replaces colons (`: ` → em dash), is limited to 255 characters (overflow goes to **Notes**), and **Title for Backups table** copies that value, wrapping it in double quotes when it contains a comma or `/`. **Date downloaded** is always the first download. When a tab has an optional **Date updated** column, publish writes the date `check_source` last found a change for that project (blank for projects never updated).

**New sources:** each new `sources.<name>` section (and configs created by `python main.py setup`) should include `inventory_sheet_format: baserow_batch`, `baserow_contact`, and `default_metadata_available: false`. Existing CDC/AHRQ-style sources keep the global `data_inventories` default unless they set these keys.

Create those pieces from an existing source (database, download folder, and config section). Every new source uses the shared inventory spreadsheet `1WwOfNtWUvMC69HCTO95Rk-KbjpVwZWJilgeihbdv_3A`. The script adds a worksheet named with the source initials and copies row 1 from the tab `Baserow Batch Import Template (please download)`. The new database has the pipeline tables only; NPS hierarchy tables are created when NPS sourcing runs. The DataLumos password is left blank.

```powershell
python scripts/start_new_source.py nrc
python scripts/start_new_source.py nrc --template nps
python scripts/start_new_source.py nrc --dry-run
```

The new source becomes the active `source` in `config.json`. Create the DataLumos login yourself, then set `sources.<name>.datalumos_password`.

**NRC daily event notifications:** daily reports listed on the year indexes, saved as PDFs of the rendered report with the site header, menus, and form controls left out. While a year is in progress, files land in `C:\DataRescue\NRCData\NRC000005\{year}\{mm}\` as `{YYYYMMDD}en.pdf`. When every month of a year has been collected, those month folders are zipped to `{year}.zip` in the project folder (month folders at the top of the zip, as in `2020.zip`) and the loose year folder is removed. `event_notification_manifest.csv` stays in the project folder. PDFs already saved are skipped. Omit `--month` for every month of a year. `--through` sets the last year.

```powershell
python scripts/collect_event_notifications.py --year 2026 --month 9
python scripts/collect_event_notifications.py --year 2024
python scripts/collect_event_notifications.py --year 1999 --through 2026
```

**Config-only:** Parameters without a CLI column can only be set in the config file (or use defaults).

### Config file format

Create `config.json` in the project root:

```json
{
  "log_level": "INFO",
  "num_rows": 10,
  "db_path": "drp_pipeline.db",
  "storage_implementation": "StorageSQLLite",
  "sourcing_url_column": "URL",
  "base_output_dir": "C:\\Documents\\DataRescue\\DRPData",
  "datalumos_username": "your@email",
  "datalumos_password": "your-password",
  "upload_headless": false,
  "upload_timeout": 60000,
  "google_sheet_id": "1OYLn6NBWStOgPUTJfYpU0y0g4uY7roIPP4qC2YztgWY",
  "google_credentials": "C:\\path\\to\\service-account.json",
  "google_sheet_name": "CDC",
  "google_username": "Your username",
  "gwda_your_name": "Your Name"
}
```

For Google Sheets setup, see [GOOGLE_SHEETS_SETUP.md](GOOGLE_SHEETS_SETUP.md).

---

## 3. SPA usage

### Running the SPA

1. **Backend:**  
   ```bash
   flask run
   ```
   Or via the orchestrator (debug + auto-reload on by default):  
   ```bash
   python main.py collect_interactively
   ```
   Set ``FLASK_DEBUG=0`` for production-like mode, or ``FLASK_USE_RELOADER=0`` during
   long upload/publisher runs so Flask does not restart mid-stream.
   To work through ADC (or other) projects already marked `collected - external archive`
   instead of `sourced`:
   ```bash
   python main.py collect_interactively --external-archive
   ```
   Optional: `--start N` to begin at a specific DRPID. Use `--ids 5,7,10-12` to
   process an explicit list (incompatible with `-n` and `--start`). Use `--retry`
   to process `<prereq>-error` projects and clear errors on success.

2. **Frontend (development):**  
   ```bash
   cd interactive_collector/frontend && npm run dev
   ```
   Vite proxies `/api` and `/extension` to the Flask backend (the extension launcher must hit Flask, not the SPA).

   Dev-mode on `:5000` (Flask stays the public port with hot reload):

   - Start Vite (keeps running on `:5173`):  
     ```bash
     cd interactive_collector/frontend && npm run dev
     ```
   - Start Flask in debug mode (Flask on `:5000` proxies SPA requests to Vite):
     ```bash
     flask --app .\interactive_collector\app run --debug
     ```
   - Open `http://127.0.0.1:5000/`

   (If your Vite dev server is at a different origin/port, set `VITE_DEV_ORIGIN`.)

3. **Production:**  
   Build with `npm run build`, then Flask serves the built app at `/collector/`.

### Executing modules

To run a given module, e.g., source, upload, publish, just press the corresponding button on the main page. Output will be shown in the log window.

**Stale build on `:5000`:** Flask serves the **pre-built** SPA from `interactive_collector/frontend/dist`. The pipeline log is streamed as **NDJSON** and the UI parses each line. If you change the frontend TypeScript but do not rebuild, you will see raw frames like `{"line":...}` and `{"ping":true}` in the log pane, and lines can appear “missing” because nothing is decoding them. Fix: run `cd interactive_collector/frontend && npm run build`, or use **`http://127.0.0.1:5173/`** with `npm run dev` so Vite serves the current sources (Vite proxies `/api` to Flask).

**Upload, publisher, and other long runs:** With `--debug`, Flask’s stat **reloader** watches files and can restart the server while `/api/pipeline/run` is still streaming logs. The SPA then shows a network error (`net::ERR_CONNECTION_RESET`) and the log stops. Start the backend with reload disabled, for example:

```bash
flask --app .\interactive_collector\app run --debug --no-reload
```

(You can keep the interactive debugger; only automatic restarts are off.)

#### Parameters
`Start DRPID` - Begin scanning the database for the specified project and work from there. Blank means to start from the beginning.
`Max Rows` - Only execute this many projects, then exit. Blank means no limit.
`Log level` - Display log messages with this severity or higher.
`Max Workers` - Use multithreaded executors to speed things up.

### Pipeline chat (main page)

The SPA main page includes a **Pipeline Chat** panel that maps natural-language
requests to MCP 1 tools through the backend.

- Read-only tools execute immediately.
- Mutating tools return a proposal and require explicit **Confirm action**.
- Pending confirmations are session-bound and expire automatically.

Examples:

- `database status`
- `what's the next eligible project for collection`
- `call list_projects({"status":"sourced","limit":5})`
- `call run_module({"module":"collect","dry_run":true})`


### Interactive collector

Most modules run as batch processes. The Interactive collector is the exception. 
Make sure you have installed the browser extension. See [Setup](Setup.md#browser-extension-optional)

Start the collector by pressing the `Interactive collector` button.
The UI will initially load the first project eligible for collection. Now press **Copy & Open**. The source URL for the project will open in another tab.

**Add** (SPA toolbar): use this when you want to collect a page that is not already in the database as the next eligible project. Click **Add**, enter a **source URL** in the prompt (`http` or `https` only), and confirm. The backend creates a new row (`Storage.create_record`), sets `status` to `sourced` (same as sourcing), returns a new **DRPID**, loads that project in the UI, then runs the same **Copy & Open** flow (launcher URL, extension context, downloads watcher). If that URL already exists as a project’s `source_url`, the server responds with an error and nothing is created.
A **Save as PDF** button will be overlaid in the lower right corner. Press this convert the current web page's HTML to PDF and save it in the output folder created for this project. 
Now explore the links on the source page to find other relevant pages and/or datasets. As you encounter HTML pages of interest, press **Save as PDF**. If you click on a link which results in a download that would otherwise end up in your Downloads folder, the collector will intercept the downloaded file and move it to the output folder for the project. 

**Download all data links:** On catalog pages with many file links (for example [CMS public use files](https://www.cms.gov/marketplace/resources/data/public-use-files)), use **Download all data links** instead of clicking each file. In the extension (while **Collecting**), a purple button appears above **Save as Markdown**; it scans the main page content for PDF, CSV, ZIP, and similar links and skips header, footer, and navigation. The collector SPA has the same button in the top rail when a source URL is loaded—it fetches the source page server-side and downloads the same kinds of links. Downloads run one at a time with a short delay between files; use **Pause**, **Resume**, or **Cancel** while a batch is running. Links already on the scoreboard are skipped.

**Fill metadata:** After a project is loaded, **Fill metadata** reads the title, summary, and files already in the project folder. It fills empty geography, data type, and start and end dates when those values are written in that text or in the files (for example "since Q4 2000", "United States", or a Year column). Keywords come from the title and summary, and from a column labeled keywords, subjects, topics, or tags. Column headings are not used as keywords. Start and end are both a year (`YYYY`) or both a full date (`YYYY-MM-DD`). An end date later than today is stored as today. A state column with more than eight states, including cells that list several states, is stored as United States. It leaves a field blank when the evidence is not there, and it does not replace a value you already entered. Click **Save** to store the result.

The collector also attempts to preload the Metadata fields where possible. Update these fields (typically from the source page) by manual entry or copy/paste.

Continue navigating until you have collected all the data that is appropriate for this project. Now press **Save**. The database will be updated to say that collection is complete `status = 'collected'` and to save the metadata values. Now press **Next** to load the next eligible project and repeat.

If the source page has no useful information, e.g., the datasets have been deleted or can't be found, press **No Links**. The project is updated in the database to record this status (`status = 'no links'`) and the project is not subject to further processing.

If you don't want to keep working on the current project, but want to come back later, e.g., the project will need more elaborate scripting, press **Skip**. A dialog will come up and ask for a reason. The database will be updated to `status = collector hold - {reason}`

If you want to work on a particular DRPID (not necessarily the next eligible), enter the id in the **Load DRPID** field and press **Load**.

The **Scoreboard** field keeps track of the files which have been collected for the given project.
The extension is considered to be active when `collecting`. The **Save as PDF** button and the capture of downloaded files is only active when in collecting mode. We enter this mode when **Copy & Open** is pressed, and exit when **Save**, **No Links**, or **Skip** is pressed. You may also exist collecting mode by clicking on the **Collecting** indicator.

---

## 4. Command line usage

This mode is similar to pressing the buttons on the SPA to run a particular module, but might be better suited to run batch processing.

### Basic invocation

```bash
python main.py <module> [options]
```

**Examples:**

```bash
python main.py source
python main.py collect --num-rows 20 --max-workers 2
python main.py collect --source usfs --refresh --ids 12-14
python main.py collect_interactively
python main.py upload --num-rows 5
python main.py publish
python main.py republish --refresh --ids 1
python main.py clean_inprogress --log-color
python main.py clean_inprogress --keep-ids 1346
```

`collect --refresh` selects `source_changed` projects for every source. It downloads only the files the source check marked added or changed. A metadata-only change downloads no publication files. USFS also reprints the three page PDFs; EPA and SSA (Data.gov) reprint `catalog_page.pdf`. Files that fit set `collected - refresh`. The same 1 GiB and 25 GiB rules as a first collect set `collected - large - refresh` or `collected - xlarge - refresh` for the changed set. `datalumos_id`, `published_url`, and `download_date` stay unchanged. The collect date is stored as `refresh_collect_date`, and the latest `Update History.txt` section uses that date. The new catalog metadata is written to the database. `num_files` and `file_size` keep the archived copies of changed files and reprinted page PDFs, and they add the dated folder and this update's `Update History.txt`. Files the catalog dropped stay counted, because they stay on DataLumos. A source that has no refresh downloader yet records an error and does not collect.

`upload` selects those refresh statuses along with the first-collect ones. The row already has a `datalumos_id`, so upload posts metadata and the files in the refresh folder to that project. Before it writes the summary, Alternative URL, Collection notes, or subject terms, upload compares the value on DataLumos with what the pipeline last published. That is the project row with the `before` values from the last source check put back. Keywords are compared as a case-insensitive set. A field that differs was edited by hand on DataLumos and is not overwritten. If the catalog also changed that field, upload adds a warning saying to merge it by hand. A changed title is saved on the project header the same way, and a hand-edited title is kept. Refresh collection notes keep the original download date and add `(Updated YYYY-MM-DD)` from the source check. Upload creates `YYYYMMDD_UpdateHistory` from the collect date, moves each replaced top-level file into that folder, uploads the new copy at the top level, and puts `Update History.txt` in the folder. Added files go to the top level. A deferred changed file is archived the same way when `resume_upload` sends it. A small refresh finishes at `uploaded`. A large refresh finishes at `uploaded - large`, then `resume_download` and `resume_upload` run as they do for a first collect. An xlarge refresh finishes at `uploaded - xlarge` and waits for the usual resize before `resume_download`.

`republish --refresh` selects those `uploaded` rows. It checks `viewStorage` against `num_files` and `file_size`, skips GWDA, and posts `/publish` with a version title of the next version and the collect date, for example `V2 2026-12-24`. The public view URL for that version is stored in `published_url`, and the inventory sheet Download Location, Dataset Size, and Date updated are updated. Status returns to `updated_inventory`. `publish` skips uploaded rows that have `refresh_collect_date`. Missing-file repair still uses `republish` without `--refresh`, status `re-uploaded`, and the version title `added missing file`.

### Status dashboard

While `python main.py …` batches run in IDE terminals, a small local page shows each active (and recently finished) run plus project counts for the DB selected by `config.json` (`source` → `sources.<name>.db_path`).

```bash
python -m dashboard
```

Open **http://127.0.0.1:5055/** in Cursor: Command Palette → **Simple Browser: Show**. The page refreshes every 10 seconds. The top chart is completions per wall-clock hour for the last 48 hours, split into upload and publish success and failure, read from `drp_pipeline.log`. Run cards show the command line, start time, and the latest progress line (`8/47 projects avg_per_project=… eta=…`). Optional flags: `--port`, `--config`.

**Claimed-by-name across all tabs:** Tallies non-empty cells in columns whose header in **row 1 or row 2** includes the whole word `claimed` (case-insensitive; not `unclaimed` / `disclaimed`). Also prints rows with **Claimed** filled and every **Download Location** header column empty (header contains the substring `download location`, case-insensitive)—grouped **by claimant** then **by tab** (only tabs that have both header types). Lists worksheets missing a claimed header, missing a download-location header, and the **union** of those. Same script also reports URL-filled-but-unclaimed rows (`sourcing_url_column`). Downloads the spreadsheet once as XLSX using `google_sheet_id` and `google_credentials`:

```bash
python scripts/tally_data_inventories/tally_claimed_all_tabs.py
```

**FERC metadata backfill:** Projects already collected can be filled the same way. Empty fields are written; stored values stay unless `--overwrite` is set. `--overwrite` also clears a field when the new inference leaves it empty. `dictionary.csv` is ignored. Column names with underscores, such as `Issuance_Date`, count as date or state columns. A table over 30 MB is skipped, and dates or states in a table are used only when the preview includes the whole file (at most 20,000 data rows).

```bash
python scripts/infer_ferc_metadata.py
python scripts/infer_ferc_metadata.py --dry-run --ids 27,34
```

**Workflow order:** source → collect / collect_interactively → upload → publish. Optional: clean_inprogress for stuck DataLumos projects.

### Modules

| Module | Purpose |
|--------|---------|
| **source** | Fetches candidate URLs from the configured spreadsheet or catalog API, checks duplicates, creates DB records (new rows append unless `delete_all_db_entries` is true in config and/or `--delete-all-db-entries` on the CLI). Spreadsheet sourcing requires `google_sheet_id`. Use `--sourcing-mode` to control which sheet rows are selected (see below). When `source` is `nps`, walks IRMA Collection 9688 and sources one DataLumos project per unique IRMA Project with public Digital Files (default Program: APHN `2310251`). A Project is skipped when every public Product is already stored under an earlier Project. NPS rows use agency Department of the Interior and office National Park Service; the IRMA hierarchy is stored only in `collection_notes`; Project Start/End dates and Units/Geography become `time_start`/`time_end` and `geographic_coverage`. `nps_projects.public_file_count` and `projects.num_files` start as the recursive public Digital File total (Project files plus all public descendant Products). DOIs from IRMA citations are stored in the summary, landing-page JSON, and `DOI:` lines in `collection_notes`. When `source` is `ferc`, lists datasets from `https://api.data.ferc.gov/v1/data-assets/` and creates one project per dataset landing page. Agency is Federal Energy Regulatory Commission, office is the asset program office, and summary is the dataset description. Requires `ferc_api_key`. |
| **collect** (Socrata) | Collects data and metadata from Socrata-hosted pages (e.g. data.cdc.gov). Processes `status="sourced"`. |
| **collect** (catalog.data.gov) | Collects download links from catalog.data.gov dataset pages. Processes `status="sourced"`. |
| **collect** (SSA) | When `source` is `ssa`, harvests catalog.data.gov SSA dataset pages: expands Complete Metadata before saving a catalog PDF, prints HTML resources as PDFs named from the page `<title>`, and downloads every non-HTML resource (any format, including Word documents) using the URL basename (e.g. `names.zip`). A link whose URL does not name a file type and whose server answers with an HTML page (for example EPA's `em4ef.home`) is printed as a PDF instead, with a project warning. When such a link has no real catalog format (the Resources list shows `FILE` or part of the URL, as for DOI and GitHub reference links), it is skipped. Processes `status="sourced"`. |
| **collect** (FERC) | When `source` is `ferc`, saves `landing_page.pdf`, `dataset.csv` (paged from the data API), `details.json` when the details endpoint returns a body, and `dictionary.csv` from the landing page's embedded dictionary when present, otherwise from the API dictionary. Then fills `time_start`, `time_end`, `data_types`, and `geographic_coverage` with the same inference as the interactive collector Fill metadata button (title, summary, and `dataset.csv`). Keywords are a short list for that dataset family: ICPSR subject terms where the thesaurus has one, plus the form or program name a reader would search (`Form 552`, `market-based rates`, `hydropower`). Processes `status="sourced"`. |
| **collect** (NPS) | When `source` is `nps`, downloads public IRMA Digital Files for each sourced Project. Products become subfolders named from the product title (no IRMA id). Each Product is fetched and downloaded before the next one starts. Duplicate holdings with the same filename and size are skipped; same-name files of different sizes keep a `_2` suffix. A DownloadFile URL that returns an HTML app/error page is an error (HTTP status, Content-Type, redirect, and page title are recorded) and collection of that project stops. Project-level Digital Files land in the `NPS000xxx` folder root (not `_project_files`). Data Table Info is saved as UTF-8-sig per-file CSVs (`{stem}_data_table_info.csv`) next to those files and in each product folder. Existing `_project_files` contents are moved up on collect. Landing-page metadata is written as `project_metadata.json` and `product_metadata.json`, including the IRMA Collection > Program > Project breadcrumb (products append a Product segment), Units/Geography, and any DOI from the citation. After collection, `projects.num_files` and `nps_projects.public_file_count` count files already on disk plus Digital Files that were not downloaded. `projects.file_size` is that on-disk total plus catalog sizes of Digital Files that were not downloaded, including Products that are only sized after the 1 GB budget. Those undownloaded files are listed in `status_notes` (with `in <product folder>` when the file belongs in a subfolder), and `aria2_inputs/NPS######.cmd` is written so aria2 saves each file into that folder. Agency is Department of the Interior; office is National Park Service. External Links and restricted files are skipped. Processes `status="sourced"`. Output folders are not wiped on retry. |
| **collect** (CMS) | Collects data from data.cms.gov API pages. Processes `status="sourced"`. |
| **collect_interactively** | Flask app for manual collection; SPA at `/collector/`. Under active development; not managed by the orchestration MCP. |
| **upload** | Uploads collected data to DataLumos. Requires `datalumos_username`, `datalumos_password`. Creates the project, posts metadata, and uploads files through the deposit API. A refresh row already has a `datalumos_id`, so that id is kept and the refresh folder is posted to it. A large or xlarge refresh then uses `resume_download` and `resume_upload`. Files are `POST /uploadRawFile` (or `POST /uploadZipFile` when the folder has subfolders), four at a time, using the saved bearer token, so the project page is not opened. The browser stays open for the batch and signs in again when a deposit call is rejected or the browser lands on the login page. The next command in the same terminal reuses the token and cookies. A different terminal does not. A failed sign-in is retried on that same project up to 3 times, waiting 10–60 seconds between tries. The deposit token is read once after login and kept for the rest of the batch, so later projects do not open the workspace again. `--ui-upload` (or `upload_via_ui` in config) keeps the browser form for creation and metadata and the project-page file modal. The log line `Deposit API create and metadata took` is the time for that API portion. Processes `collected - xlarge`, then `collected - large`, then legacy `collected - large file`, then `collected`. The number of files on disk is compared with ``num_files`` before the project is created. A file is accepted when the deposit response is the queued object. An empty body means that file is already in the project: the upload records a warning, skips that file, and continues with the rest. The progress line names the file and its size. Projects with subfolders use ``/uploadZipFile`` (the ``num_files`` check is skipped). Large and xlarge projects also skip that check, because `num_files` includes files that were not downloaded. |
| **resume_download** | Downloads catalog files deferred at collection. Accepts `uploaded - large` and `resized`. Success status is `downloaded`. A retry continues with files that are not yet complete. |
| **resume_upload** | Uploads files added by `resume_download` to the existing DataLumos project. Accepts `downloaded`. Success status is `finish wait`. The operator then sets status to `uploaded` before `publish`. |
| **publish** | Nominates the source URL to GWDA unless that URL is already on the GWDA list, then publishes on DataLumos over the deposit API and optionally updates Google Sheet. `GET /viewStorage` must match ``num_files`` (plus product folders) and ``file_size``. `GET /viewVersions` must list no public version (`V1` or later, and not `UNPUBLISHED`); a project DataLumos has already published is left alone. `republish` and `republish --refresh` do not do that check. Publish Data is `POST /publish` with the terms-dialog answers (no disclosure, not sensitive, public download, no embargo, Public Domain Mark, deposit agreement). The public view URL is opened in the browser and must show the published project before status becomes `published`. The publish POST can return before that page is up, so the check retries for about 90 seconds. The log line `Deposit API publish took` is that POST and the terms reads. The browser stays open for the login token and GWDA, and signs in again when a deposit call is rejected or the browser lands on the login page. The next command in the same terminal reuses the token and cookies. A different terminal does not. That token is kept for the rest of the batch, so GWDA leaving the DataLumos page does not open the workspace again. Google Sheet edits take a file lock, so only one publish process writes the sheet at a time and a second process waits until that row is saved. A rejected deposit token signs in once and retries that project. Processes `status="uploaded"`. |
| **clean_inprogress** | Deletes DataLumos projects in Deposit In Progress state (no DB writes). Use `--keep-ids` with DRPIDs (ranges ok) to skip deposits that still have a `datalumos_id` in the DB — those workspace projects are left alone even when still In Progress. |
| **noop** | No-op; useful for testing. |

### Sourcing modes

`--sourcing-mode` (or `sourcing_mode` in config) controls which spreadsheet rows are selected:

| Mode | Rows selected |
|------|---------------|
| `unclaimed` (default) | `Claimed` empty **and** `Download Location` empty — unworked rows available for new collection |
| `completed` | `Download Location` non-empty — rows already manually archived |
| `all` | Any row with a non-empty URL, regardless of claim state |

`sourcing_url_prefix` is applied on top of the mode filter in all cases.

**Dev/test workflow:** use `completed` mode with a separate database to benchmark the automated pipeline against prior manual work:

```bash
python main.py source --sourcing-mode completed --num-rows 10 --db-path benchmark.db
python main.py collect --db-path benchmark.db
# compare benchmark.db results against the Download Location column in the sheet
```

### Database

You can create different databases to keep track of sets of projects, e.g. different sources. Just use `--db-path` or `db_path` in config. The default is `drp_pipeline.db`. An empty database will be created if none exists at the specified (or default) path.


### Batch and concurrency

- `--num-rows` / `num_rows` — Limits projects or URLs per run (omit for unlimited).
- `--max-workers` — Concurrent projects for modules that support it (default: 1).
- `--max-project-size` / `max_project_size` — Largest `file_size` `upload_large_files` will take for `uploaded - large file` (default `25GB`). A bare number is gigabytes (`40` or `40GB`). `uploaded - expanded` stays uncapped.
- **Ctrl-C** — During a project batch, the first press finishes the project already running and then stops. A second press stops immediately. Outside a project batch (for example sourcing, or the interactive collector), one press still stops immediately. On Windows, an aria2 download keeps running through the first press; the second press stops that download.

### Data.gov look-back report

`scripts\datagov_lookback_report.py` is a read-only check of a Data.gov source (`epa`, `ssa`) against the current catalog. It does not download files or change the database.

```powershell
python scripts\datagov_lookback_report.py epa
python scripts\datagov_lookback_report.py ssa --no-probe
```

- `debug\lookback_<source>_missed_files.csv` — files on sourced projects that the old download allowlist skipped (for example Word documents), with a live check of each link (`file`, `web page`, `http error`, `unreachable`) and its size.
- `debug\lookback_<source>_unsourced.csv` — public catalog datasets with no project, and whether they qualify only under the new any-non-HTML rule.
- `--no-probe` skips the live link check.

---

## 5. Running tests

From the project root, run the full test suite:

```bash
python -m pytest -v
```

To run only the interactive collector tests:

```bash
python -m pytest interactive_collector/tests -v
```

### Coverage

To measure line coverage (requires `pytest-cov`):

```bash
python -m pytest --cov=. --cov-report=term-missing
```

This prints per-file coverage and highlights missing lines. Overall coverage is summarized at the end (e.g. ~77% for the full suite).
