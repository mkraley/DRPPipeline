"""
Date a published project was last updated from its source.

The value is the ``checked_at`` date of the project's ``source_changes`` row,
which ``check_source`` rewrites each time it finds a difference. Projects that
were never updated have no row and get an empty value.

Example:
    date_updated_for({"DRPID": 12})  # "2026-12-20" or ""
"""

from __future__ import annotations

import sqlite3
from typing import Any

from check_source.SourceCheckPersist import sqlite_connection
from storage.SourceChangeStore import SourceChangeStore
from utils.Logger import Logger

DATE_UPDATED_COLUMN = "Date updated"


def date_updated_for(project: dict[str, Any]) -> str:
    """
    Return ``YYYY-MM-DD`` of the latest source update, or an empty string.

    A missing catalog page (``page_gone``) is not an update.

    Args:
        project: Project record with ``DRPID``.
    """
    drpid = project.get("DRPID")
    if drpid is None:
        return ""
    try:
        row = SourceChangeStore(sqlite_connection()).get(int(drpid))
    except (sqlite3.Error, TypeError, ValueError) as exc:
        Logger.debug("No source-change date for DRPID %s: %s", drpid, exc)
        return ""
    if row is None or row.page_gone:
        return ""
    return row.checked_at[:10]
