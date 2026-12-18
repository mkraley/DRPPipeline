"""
Compare the old Data.gov download allowlist with the current non-HTML rule.

Before December 2026 the Data.gov collector dropped any catalog resource whose
format was not in ``FILE_FORMATS`` and whose URL suffix was not in
``FILE_SUFFIXES`` (for example Word documents). The current rule keeps every
non-HTML resource. These helpers list the resources the old rule skipped.

Example:
    for entry in missed_distributions(search_result):
        print(entry.url, entry.fmt)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from collectors.SsaCatalogJsonLd import format_from_encoding
from sourcing.DataGovCandidateFetcher import FILE_FORMATS, FILE_SUFFIXES, is_html_url


@dataclass(frozen=True)
class CatalogDistribution:
    """One catalog resource URL with its format label."""

    url: str
    fmt: str
    url_kind: str


def distribution_entries(result: dict[str, Any]) -> list[CatalogDistribution]:
    """
    Return one entry per distinct resource URL in a GSA search result.

    ``downloadURL`` is preferred; ``accessURL`` is used when no download URL
    is listed, because the catalog page shows both kinds as resources.

    Args:
        result: One GSA catalog search result.
    """
    dcat = result.get("dcat") if isinstance(result.get("dcat"), dict) else {}
    distributions = dcat.get("distribution") or []
    if not isinstance(distributions, list):
        return []
    entries: list[CatalogDistribution] = []
    seen: set[str] = set()
    for item in distributions:
        entry = _entry_from_distribution(item)
        if entry is None or entry.url in seen:
            continue
        seen.add(entry.url)
        entries.append(entry)
    return entries


def _entry_from_distribution(item: Any) -> CatalogDistribution | None:
    """Build a distribution entry, or None when no URL is listed."""
    if not isinstance(item, dict):
        return None
    fmt = _format_label(item)
    for kind in ("downloadURL", "accessURL"):
        url = str(item.get(kind) or "").strip()
        if url:
            return CatalogDistribution(url=url, fmt=fmt, url_kind=kind)
    return None


def _format_label(item: dict[str, Any]) -> str:
    """Return the catalog format, falling back to the media type."""
    fmt = str(item.get("format") or "").strip()
    if fmt:
        return fmt
    return format_from_encoding(str(item.get("mediaType") or ""), "")


def old_rule_accepts(url: str, fmt: str) -> bool:
    """
    Return True when the pre-December allowlist downloaded this resource.

    Args:
        url: Resource URL.
        fmt: Format label from the catalog.
    """
    if is_html_url(url, fmt):
        return False
    if fmt.strip().upper() in FILE_FORMATS:
        return True
    return Path(urlparse(url).path).suffix.lower() in FILE_SUFFIXES


def new_rule_accepts(url: str, fmt: str) -> bool:
    """Return True when the current rule downloads this resource (any non-HTML)."""
    return bool(url.strip()) and not is_html_url(url, fmt)


def missed_distributions(result: dict[str, Any]) -> list[CatalogDistribution]:
    """
    Return resources the current rule downloads but the old rule skipped.

    Args:
        result: One GSA catalog search result.
    """
    return [
        entry
        for entry in distribution_entries(result)
        if new_rule_accepts(entry.url, entry.fmt)
        and not old_rule_accepts(entry.url, entry.fmt)
    ]
