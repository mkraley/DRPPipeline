"""
Read Content-Length and Last-Modified without downloading a file body.
"""

from __future__ import annotations

from email.utils import parsedate_to_datetime

import requests


class HttpFileProbe:
    """HEAD a catalog file URL and return size and a calendar modification date."""

    def probe(self, url: str) -> tuple[int | None, str | None]:
        """
        Return ``(content_length, YYYY-MM-DD)`` for ``url``.

        Missing headers and failed requests return None for that value.

        Args:
            url: File URL from the catalog.

        Returns:
            Byte length and modification date, either of which may be None.
        """
        try:
            response = requests.head(url, allow_redirects=True, timeout=30)
        except requests.RequestException:
            return None, None
        if response.status_code >= 400:
            return None, None
        return _content_length(response.headers.get("Content-Length")), _modified_date(
            response.headers.get("Last-Modified")
        )


def _content_length(value: str | None) -> int | None:
    """Parse a Content-Length header."""
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _modified_date(value: str | None) -> str | None:
    """Return the Last-Modified header as ``YYYY-MM-DD``."""
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
