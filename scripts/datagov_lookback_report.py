"""
Read-only look-back report for a Data.gov source (EPA, SSA, ...).

Writes two CSV files to ``debug\\``:

* ``lookback_<source>_missed_files.csv``: files on sourced projects that the
  old download allowlist skipped, with a live check of each link.
* ``lookback_<source>_unsourced.csv``: catalog datasets with no project.

Usage (from repo root):

    python scripts\\datagov_lookback_report.py epa
    python scripts\\datagov_lookback_report.py ssa --no-probe
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from sourcing.DataGovCatalogClient import DataGovCatalogClient  # noqa: E402
from utils.Logger import Logger  # noqa: E402
from verify.DataGovLookback import (  # noqa: E402
    MISSED_COLUMNS,
    UNSOURCED_COLUMNS,
    DataGovLookback,
)
from verify.LookbackLinkProbe import LookbackLinkProbe  # noqa: E402

_PROJECT_FIELDS = (
    "DRPID", "source_url", "folder_path", "datalumos_id", "published_url", "title",
)


def source_settings(config: dict[str, Any], source: str) -> dict[str, str]:
    """
    Return db path, API key, and organization slug for one source.

    Args:
        config: Parsed ``config.json``.
        source: Source key, e.g. ``epa``.

    Raises:
        ValueError: When the source or its API key is not configured.
    """
    settings = (config.get("sources") or {}).get(source)
    if not isinstance(settings, dict):
        raise ValueError(f"Source {source!r} is not in config.json")
    api_key = str(settings.get("gsa_api_key") or config.get("gsa_api_key") or "")
    if not api_key:
        raise ValueError(f"Source {source!r} has no gsa_api_key")
    return {
        "db_path": str(settings.get("db_path") or f"{source}.db"),
        "api_key": api_key,
        "org_slug": str(settings.get("org_slug") or source),
    }


def load_projects(db_path: Path) -> list[dict[str, Any]]:
    """
    Read project rows from a pipeline database without modifying it.

    Args:
        db_path: SQLite database path.
    """
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        columns = {row[1] for row in con.execute("pragma table_info(projects)")}
        fields = [field for field in _PROJECT_FIELDS if field in columns]
        cursor = con.execute(f"select {', '.join(fields)} from projects")
        return [dict(zip(fields, row)) for row in cursor.fetchall()]
    finally:
        con.close()


def write_csv(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> None:
    """Write rows to a UTF-8-sig CSV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    """Run the look-back for one source and write the CSV reports."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("source", help="Source key in config.json (e.g. epa, ssa)")
    parser.add_argument("--no-probe", action="store_true",
                        help="Skip the live check of missed-file links")
    parser.add_argument("--out-dir", default=str(_REPO_ROOT / "debug"))
    args = parser.parse_args(argv)
    Logger.initialize(log_level="INFO", log_file=False)

    config = json.loads((_REPO_ROOT / "config.json").read_text(encoding="utf-8-sig"))
    settings = source_settings(config, args.source)
    projects = load_projects(_REPO_ROOT / settings["db_path"])
    client = DataGovCatalogClient(org_slug=settings["org_slug"], api_key=settings["api_key"])
    probe = None if args.no_probe else LookbackLinkProbe()
    missed, unsourced, summary = DataGovLookback(client, projects, probe=probe).run()

    out_dir = Path(args.out_dir)
    write_csv(out_dir / f"lookback_{args.source}_missed_files.csv", MISSED_COLUMNS, missed)
    write_csv(out_dir / f"lookback_{args.source}_unsourced.csv", UNSOURCED_COLUMNS, unsourced)
    print(f"{args.source}: {len(projects)} projects in {settings['db_path']}")
    for key, count in sorted(summary.items()):
        print(f"  {key}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
