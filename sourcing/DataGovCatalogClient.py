"""
HTTP client for Data.gov organization catalogs via the GSA Catalog API.

Uses api.gsa.gov technology/datagov v4 search (not the retired CKAN action
API). Requires an api.data.gov key in ``Args.gsa_api_key``.

The service sometimes answers HTTP 429 with a "Site unavailable" page even
when the key has quota left, so 429 responses are retried with growing waits.
"""

from __future__ import annotations

import time
from typing import Any

import requests

from utils.Args import Args
from utils.Logger import Logger
from utils.url_utils import requests_verify

GSA_SEARCH_URL = "https://api.gsa.gov/technology/datagov/v4/search"
DEFAULT_PER_PAGE = 50
DEFAULT_TIMEOUT_SEC = 60
DEFAULT_RETRY_WAITS_SEC: tuple[float, ...] = (30.0, 60.0, 120.0, 240.0)
_MAX_RETRY_AFTER_SEC = 600.0


class DataGovCatalogClient:
    """Fetch paginated Data.gov dataset search results for one organization."""

    def __init__(
        self,
        *,
        org_slug: str,
        api_key: str | None = None,
        per_page: int = DEFAULT_PER_PAGE,
        timeout_sec: int = DEFAULT_TIMEOUT_SEC,
        retry_waits_sec: tuple[float, ...] = DEFAULT_RETRY_WAITS_SEC,
    ) -> None:
        """
        Initialize the catalog client.

        Args:
            org_slug: Data.gov organization slug (for example ``ssa`` or ``epa``).
            api_key: api.data.gov key; defaults to ``Args.gsa_api_key``.
            per_page: Results per search page.
            timeout_sec: HTTP timeout per request.
            retry_waits_sec: Seconds to wait before each retry after HTTP 429.
        """
        slug = org_slug.strip()
        if not slug:
            raise ValueError("org_slug is required for Data.gov catalog sourcing")
        self._api_key = api_key if api_key is not None else _api_key_from_args()
        self._org_slug = slug
        self._per_page = per_page
        self._timeout_sec = timeout_sec
        self._retry_waits_sec = retry_waits_sec

    @property
    def org_slug(self) -> str:
        """Return the configured organization slug."""
        return self._org_slug

    def fetch_search_page(self, *, after: str | None = None) -> dict[str, Any]:
        """
        Fetch one search page for the configured organization.

        Args:
            after: Cursor from a previous response, or None for the first page.

        Returns:
            Parsed JSON object with ``results`` and optional ``after``.

        Raises:
            ValueError: When the API key is missing.
            RuntimeError: When the API returns an error status or invalid JSON,
                or still answers HTTP 429 after every retry.
        """
        if not self._api_key:
            raise ValueError(
                "Data.gov catalog sourcing requires gsa_api_key "
                "(free key from https://api.data.gov/)."
            )
        response = self._get_with_retry(self._search_params(after))
        return _parse_response(response)

    def close(self) -> None:
        """No persistent resources; provided for fetcher symmetry."""
        return

    def _search_params(self, after: str | None) -> dict[str, str | int]:
        """Build query parameters for one search page."""
        params: dict[str, str | int] = {
            "org_slug": self._org_slug,
            "per_page": self._per_page,
            "sort": "last_harvested_date",
        }
        if after:
            params["after"] = after
        return params

    def _get_with_retry(self, params: dict[str, str | int]) -> requests.Response:
        """Send the search request, waiting and retrying after HTTP 429."""
        attempt = 0
        while True:
            response = self._get(params)
            if response.status_code != 429 or attempt >= len(self._retry_waits_sec):
                return response
            wait = _retry_after_seconds(response) or self._retry_waits_sec[attempt]
            attempt += 1
            Logger.warning(
                "Data.gov catalog API HTTP 429; waiting %.0fs before retry %s of %s",
                wait,
                attempt,
                len(self._retry_waits_sec),
            )
            time.sleep(wait)

    def _get(self, params: dict[str, str | int]) -> requests.Response:
        """Send one search request."""
        try:
            return requests.get(
                GSA_SEARCH_URL,
                headers={"X-Api-Key": self._api_key, "Accept": "application/json"},
                params=params,
                timeout=self._timeout_sec,
                verify=requests_verify(),
            )
        except requests.RequestException as exc:
            raise RuntimeError(f"Data.gov catalog request failed: {exc}") from exc


def _parse_response(response: requests.Response) -> dict[str, Any]:
    """Return the JSON payload or raise a clear error."""
    if response.status_code == 429:
        raise RuntimeError(
            "Data.gov catalog API rate limit exceeded (HTTP 429) after retries. "
            "Wait and retry, or use a personal api.data.gov key."
        )
    if response.status_code >= 400:
        raise RuntimeError(
            f"Data.gov catalog API HTTP {response.status_code}: "
            f"{response.text[:300]}"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("Data.gov catalog API returned non-JSON") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("Data.gov catalog API returned an unexpected JSON type")
    return payload


def _retry_after_seconds(response: requests.Response) -> float | None:
    """Return a numeric Retry-After header, capped, or None."""
    raw = str(response.headers.get("Retry-After") or "").strip()
    try:
        seconds = float(raw)
    except ValueError:
        return None
    return min(seconds, _MAX_RETRY_AFTER_SEC) if seconds > 0 else None


def _api_key_from_args() -> str:
    """Return the configured GSA API key, or empty when unset."""
    return str(getattr(Args, "gsa_api_key", None) or "").strip()
