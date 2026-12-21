"""
Parse HTTP date headers into calendar dates.

Example:
    last_modified_date("Wed, 12 Nov 2026 08:00:00 GMT")  # "2026-11-12"
"""

from __future__ import annotations

from email.utils import parsedate_to_datetime


def last_modified_date(value: str | None) -> str | None:
    """
    Return a ``Last-Modified`` header value as ``YYYY-MM-DD``.

    Args:
        value: Raw header value, or None when the server sent none.

    Returns:
        The calendar date, or None when the header is missing or unparseable.
    """
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
