"""
Decide whether a published project is due for another source check.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from utils.Args import Args


def due_projects(
    projects: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """
    Keep projects whose last source check is missing or old enough.

    Args:
        projects: Rows from ``list_eligible_projects``.
        now: Clock used for the age check. Defaults to local now.

    Returns:
        Projects that ``check_source`` should run.
    """
    clock = now or datetime.now()
    return [project for project in projects if _is_due(project, clock)]


def _is_due(project: dict[str, Any], now: datetime) -> bool:
    """Return True when this row's check time is outside the recheck window."""
    days = int(getattr(Args, "recheck_after_days", 30) or 0)
    if days <= 0:
        return True
    checked = str(project.get("last_source_check") or "").strip()
    if not checked:
        return True
    try:
        stamp = datetime.strptime(checked, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return True
    return now - stamp >= timedelta(days=days)
