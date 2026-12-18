"""
Probe catalog links for the look-back report: status, Content-Type, size.

Uses HEAD, falling back to a streamed GET when the server rejects HEAD. A host
that times out or refuses connections is not contacted again in the same run.

Example:
    probe = LookbackLinkProbe()
    outcome = probe.probe("https://www.epa.gov/data/report.docx")
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

from collectors.DataGovWebPageLinks import is_html_content_type
from utils.url_utils import BROWSER_HEADERS, requests_verify

_TIMEOUT_SEC = 20
_HEAD_REJECTED = frozenset({403, 405, 501})


@dataclass(frozen=True)
class LinkProbeOutcome:
    """Result of probing one link."""

    verdict: str
    status: int | None = None
    content_type: str = ""
    size_bytes: int | None = None


class LookbackLinkProbe:
    """Classify links as file, web page, or unreachable."""

    def __init__(self, session: requests.Session | None = None) -> None:
        """
        Initialize the probe.

        Args:
            session: Optional HTTP session (tests pass a stub).
        """
        self._session = session or requests.Session()
        self._dead_hosts: set[str] = set()

    def probe(self, url: str) -> LinkProbeOutcome:
        """
        Probe one URL and classify it.

        Args:
            url: Catalog resource URL.

        Returns:
            Outcome with verdict ``file``, ``web page``, ``http error``, or
            ``unreachable``.
        """
        host = urlparse(url).netloc.lower()
        if host in self._dead_hosts:
            return LinkProbeOutcome(verdict="unreachable")
        try:
            response = self._request(url)
        except requests.RequestException:
            self._dead_hosts.add(host)
            return LinkProbeOutcome(verdict="unreachable")
        return _outcome_from_response(response)

    def _request(self, url: str) -> requests.Response:
        """Send HEAD, retrying as a streamed GET when HEAD is rejected."""
        kwargs = {
            "allow_redirects": True,
            "timeout": _TIMEOUT_SEC,
            "headers": BROWSER_HEADERS,
            "verify": requests_verify(),
        }
        response = self._session.head(url, **kwargs)
        if response.status_code not in _HEAD_REJECTED:
            return response
        response = self._session.get(url, stream=True, **kwargs)
        response.close()
        return response


def _outcome_from_response(response: requests.Response) -> LinkProbeOutcome:
    """Build an outcome from response status and headers."""
    status = int(response.status_code)
    content_type = str(response.headers.get("content-type") or "")
    if status >= 400:
        return LinkProbeOutcome(verdict="http error", status=status, content_type=content_type)
    verdict = "web page" if is_html_content_type(content_type) else "file"
    return LinkProbeOutcome(
        verdict=verdict,
        status=status,
        content_type=content_type,
        size_bytes=_size_from_headers(response.headers),
    )


def _size_from_headers(headers: Mapping[str, str]) -> int | None:
    """Return Content-Length as an int, or None when missing or invalid."""
    raw = headers.get("content-length")
    try:
        return int(raw) if raw else None
    except (TypeError, ValueError):
        return None
