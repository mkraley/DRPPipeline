"""
Probe catalog file URLs without a browser for ``check_source``.

A source check already runs the DataLumos browser, and Playwright's sync API
allows one instance per thread. Chrome-impersonated requests also get past
sites such as ssa.gov that refuse plain Python HTTP. Some sites (GitHub) give
the impersonated request no Content-Type; a plain HEAD then supplies it, so
web pages are still recognized.

Example:
    prober = ChromeHeadProbe()
    probe = prober.probe_download("https://www.ssa.gov/data/wait.csv")
    prober.close()
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import requests

from collectors.ContentLengthProbe import ContentLengthProbe
from utils.ChromeRangeDownload import chrome_session, probe_download
from utils.url_utils import BROWSER_HEADERS

TypeLookup = Callable[[str], str | None]


class ChromeHeadProbe:
    """Reuse one Chrome-impersonated session for every file probe in a run."""

    def __init__(
        self,
        session: Any | None = None,
        content_type_lookup: TypeLookup | None = None,
    ) -> None:
        """
        Args:
            session: curl_cffi session. Opened on first probe when omitted.
            content_type_lookup: ``(url) -> Content-Type`` used when the
                impersonated probe returns none. Defaults to a plain HEAD.
        """
        self._session = session
        self._content_type_lookup = content_type_lookup or plain_head_content_type

    def probe_download(self, url: str) -> ContentLengthProbe:
        """
        Return size, access error, Content-Type, and Last-Modified for ``url``.

        Args:
            url: Catalog file URL.
        """
        if self._session is None:
            self._session = chrome_session()
        probe = probe_download(url, session=self._session)
        if probe.access_error or probe.content_type:
            return probe
        content_type = self._content_type_lookup(url)
        return replace(probe, content_type=content_type) if content_type else probe

    def close(self) -> None:
        """Close the session when one was opened."""
        closer = getattr(self._session, "close", None)
        if callable(closer):
            closer()
        self._session = None


def plain_head_content_type(url: str) -> str | None:
    """
    Return the Content-Type from a plain HEAD request, or None on failure.

    Args:
        url: Link to classify.
    """
    try:
        response = requests.head(url, headers=BROWSER_HEADERS, allow_redirects=True, timeout=30)
    except requests.RequestException:
        return None
    if response.status_code >= 400:
        return None
    return response.headers.get("Content-Type") or None
