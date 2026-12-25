"""Collect-date stamp and folder name for a refresh update."""

from __future__ import annotations

import re
from datetime import date

_HEADER_RE = re.compile(r"^(Changes in V\d+) \d{4}-\d{2}-\d{2}", re.MULTILINE)
HISTORY_NAME = "Update History.txt"


def refresh_collect_date() -> str:
    """Return today's date as ``YYYY-MM-DD``."""
    return date.today().isoformat()


def update_history_folder_name(collect_date: str) -> str:
    """
    Return the DataLumos folder name for one refresh.

    Args:
        collect_date: Collect date, ``YYYY-MM-DD``.
    """
    compact = collect_date.replace("-", "")
    return f"{compact}_UpdateHistory"


def stamp_latest_history_date(report_text: str, collect_date: str) -> str:
    """
    Rewrite the latest ``Changes in Vx`` date to the collect date.

    Args:
        report_text: Full Update History text.
        collect_date: Collect date, ``YYYY-MM-DD``.
    """
    matches = list(_HEADER_RE.finditer(report_text or ""))
    if not matches:
        return report_text
    last = matches[-1]
    stamped = f"{last.group(1)} {collect_date}"
    return report_text[: last.start()] + stamped + report_text[last.end() :]
