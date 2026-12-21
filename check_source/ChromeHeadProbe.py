"""
Probe catalog file URLs without a browser for ``check_source``.

A source check already runs the DataLumos browser, and Playwright's sync API
allows one instance per thread. Chrome-impersonated requests also get past
sites such as ssa.gov that refuse plain Python HTTP.

Example:
    prober = ChromeHeadProbe()
    probe = prober.probe_download("https://www.ssa.gov/data/wait.csv")
    prober.close()
"""

from __future__ import annotations

from typing import Any

from collectors.ContentLengthProbe import ContentLengthProbe
from utils.ChromeRangeDownload import chrome_session, probe_download


class ChromeHeadProbe:
    """Reuse one Chrome-impersonated session for every file probe in a run."""

    def __init__(self, session: Any | None = None) -> None:
        """
        Args:
            session: curl_cffi session. Opened on first probe when omitted.
        """
        self._session = session

    def probe_download(self, url: str) -> ContentLengthProbe:
        """
        Return size, access error, Content-Type, and Last-Modified for ``url``.

        Args:
            url: Catalog file URL.
        """
        if self._session is None:
            self._session = chrome_session()
        return probe_download(url, session=self._session)

    def close(self) -> None:
        """Close the session when one was opened."""
        closer = getattr(self._session, "close", None)
        if callable(closer):
            closer()
        self._session = None
