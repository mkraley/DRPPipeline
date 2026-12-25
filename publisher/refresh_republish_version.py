"""
Next DataLumos version and version title for a refresh republish.

The published URL holds the current public version. A refresh publishes the
next one. The version title is that label plus the collect date, for example
``V2 2026-12-24``.
"""

from __future__ import annotations

import re

_VERSION_IN_URL = re.compile(r"/version/V(\d+)", re.IGNORECASE)
_COLLECT_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def published_version_number(published_url: str) -> int:
    """
    Return the public version number from ``published_url``.

    Args:
        published_url: Current DataLumos view URL.

    Returns:
        The version number. A URL with no version is treated as V1.
    """
    match = _VERSION_IN_URL.search(published_url or "")
    if match is None:
        return 1
    return int(match.group(1))


def next_refresh_version(published_url: str) -> str:
    """
    Return the version label this refresh will publish.

    Args:
        published_url: Current DataLumos view URL.
    """
    return f"V{published_version_number(published_url) + 1}"


def refresh_version_title(published_url: str, collect_date: str) -> str:
    """
    Return the DataLumos version title for this refresh.

    Args:
        published_url: Current DataLumos view URL.
        collect_date: Refresh collect date, ``YYYY-MM-DD``.

    Raises:
        ValueError: When the collect date is missing or not ``YYYY-MM-DD``.
    """
    date_text = (collect_date or "").strip()
    if not _COLLECT_DATE.match(date_text):
        raise ValueError(
            "Refresh republish needs refresh_collect_date as YYYY-MM-DD"
        )
    return f"{next_refresh_version(published_url)} {date_text}"
