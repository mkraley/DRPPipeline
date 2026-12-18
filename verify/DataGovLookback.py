"""
Read-only look-back over a Data.gov organization catalog.

Pages through every catalog dataset for one organization and reports:

* files on already-sourced projects that the old download allowlist skipped;
* catalog datasets that were never sourced, and whether they qualify now.

Nothing is downloaded or written to the database.

Example:
    lookback = DataGovLookback(client, projects, probe=LookbackLinkProbe())
    missed, unsourced, summary = lookback.run()
"""

from __future__ import annotations

import time
from collections import Counter
from pathlib import Path
from typing import Any, Iterator

from collectors.DataGovFileDownloader import destination_filename
from collectors.DataGovMetadataExtractor import DataGovDownloadFile, filename_from_url
from sourcing.DataGovCandidateFetcher import (
    has_collectible_file,
    is_public_dataset,
    slug_from_source_url,
)
from sourcing.DataGovCatalogClient import DataGovCatalogClient
from utils.Logger import Logger
from verify.LookbackLinkProbe import LookbackLinkProbe
from verify.datagov_lookback_rules import (
    CatalogDistribution,
    distribution_entries,
    missed_distributions,
    old_rule_accepts,
)

MISSED_COLUMNS = [
    "DRPID", "datalumos_id", "published", "title", "catalog_url", "file_url",
    "url_kind", "format", "filename", "in_folder", "verdict", "http_status",
    "content_type", "size_bytes",
]
UNSOURCED_COLUMNS = [
    "slug", "title", "catalog_url", "reason", "file_count", "formats",
]


class DataGovLookback:
    """Compare one organization's catalog with the projects already sourced."""

    def __init__(
        self,
        client: DataGovCatalogClient,
        projects: list[dict[str, Any]],
        *,
        probe: LookbackLinkProbe | None = None,
        page_delay: float = 0.1,
    ) -> None:
        """
        Initialize the look-back.

        Args:
            client: Catalog client for the organization.
            projects: Project rows with DRPID, source_url, folder_path, etc.
            probe: Link probe for missed files; None skips probing.
            page_delay: Seconds to wait between catalog search pages.
        """
        self._client = client
        self._probe = probe
        self._page_delay = page_delay
        self._by_slug: dict[str, list[dict[str, Any]]] = {}
        for project in projects:
            slug = slug_from_source_url(str(project.get("source_url") or ""))
            if slug:
                self._by_slug.setdefault(slug, []).append(project)
        self.summary: Counter[str] = Counter()

    def run(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]], Counter[str]]:
        """
        Scan the whole catalog.

        Returns:
            ``(missed_file_rows, unsourced_rows, summary_counts)``.
        """
        missed: list[dict[str, Any]] = []
        unsourced: list[dict[str, Any]] = []
        seen_slugs: set[str] = set()
        for result in self._iter_results():
            slug = str(result.get("slug") or "").strip()
            self.summary["catalog datasets"] += 1
            seen_slugs.add(slug)
            if slug in self._by_slug:
                missed.extend(self._missed_rows(result, self._by_slug[slug]))
            else:
                row = self._unsourced_row(result, slug)
                if row is not None:
                    unsourced.append(row)
        missing = set(self._by_slug) - seen_slugs
        self.summary["sourced projects no longer in catalog"] = sum(
            len(self._by_slug[slug]) for slug in missing
        )
        return missed, unsourced, self.summary

    def _iter_results(self) -> Iterator[dict[str, Any]]:
        """Yield every search result for the organization."""
        after: str | None = None
        pages = 0
        while True:
            payload = self._client.fetch_search_page(after=after)
            results = payload.get("results") or []
            pages += 1
            for result in results:
                if isinstance(result, dict):
                    yield result
            Logger.info("Catalog page %s scanned (%s datasets so far)", pages,
                        self.summary["catalog datasets"])
            after = payload.get("after")
            if not after or not results:
                return
            if self._page_delay > 0:
                time.sleep(self._page_delay)

    def _missed_rows(
        self, result: dict[str, Any], projects: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Build report rows for files the old allowlist skipped."""
        entries = missed_distributions(result)
        if not entries:
            return []
        self.summary["sourced datasets with missed files"] += 1
        rows: list[dict[str, Any]] = []
        for entry in entries:
            probe_fields = self._probe_fields(entry.url)
            for project in projects:
                self.summary["missed file rows"] += 1
                rows.append(
                    {**_project_fields(project), **_file_fields(project, entry),
                     **probe_fields}
                )
        return rows

    def _probe_fields(self, url: str) -> dict[str, Any]:
        """Probe a missed file when a probe is configured."""
        if self._probe is None:
            return {"verdict": "not probed"}
        outcome = self._probe.probe(url)
        self.summary[f"missed files: {outcome.verdict}"] += 1
        return {
            "verdict": outcome.verdict,
            "http_status": outcome.status if outcome.status is not None else "",
            "content_type": outcome.content_type,
            "size_bytes": outcome.size_bytes if outcome.size_bytes is not None else "",
        }

    def _unsourced_row(self, result: dict[str, Any], slug: str) -> dict[str, Any] | None:
        """Classify a catalog dataset that has no project."""
        if not is_public_dataset(result):
            self.summary["unsourced: not public"] += 1
            return None
        if not has_collectible_file(result):
            self.summary["unsourced: no downloadable file"] += 1
            return None
        reason = _unsourced_reason(result)
        self.summary[f"unsourced: {reason}"] += 1
        files = [entry for entry in distribution_entries(result)
                 if entry.url_kind == "downloadURL"]
        return {
            "slug": slug,
            "title": str(result.get("title") or ""),
            "catalog_url": f"https://catalog.data.gov/dataset/{slug}",
            "reason": reason,
            "file_count": len(files),
            "formats": ", ".join(sorted({entry.fmt or "(blank)" for entry in files})),
        }


def _unsourced_reason(result: dict[str, Any]) -> str:
    """Explain why a collectible dataset has no project."""
    old_ok = any(
        entry.url_kind == "downloadURL" and old_rule_accepts(entry.url, entry.fmt)
        for entry in distribution_entries(result)
    )
    if old_ok:
        return "qualified under old rule (added or changed since sourcing)"
    return "qualifies only under new rule"


def _project_fields(project: dict[str, Any]) -> dict[str, Any]:
    """Return the project columns of a missed-file row."""
    return {
        "DRPID": project.get("DRPID"),
        "datalumos_id": project.get("datalumos_id") or "",
        "published": "yes" if project.get("published_url") else "no",
        "title": project.get("title") or "",
        "catalog_url": project.get("source_url") or "",
    }


def _file_fields(project: dict[str, Any], entry: CatalogDistribution) -> dict[str, Any]:
    """Return the file columns of a missed-file row."""
    filename = destination_filename(
        DataGovDownloadFile(label="", url=entry.url, filename=filename_from_url(entry.url))
    )
    return {
        "file_url": entry.url,
        "url_kind": entry.url_kind,
        "format": entry.fmt,
        "filename": filename,
        "in_folder": _in_folder(project.get("folder_path"), filename),
    }


def _in_folder(folder_path: Any, filename: str) -> str:
    """Report whether the file is already in the project folder."""
    if not folder_path or not Path(str(folder_path)).is_dir():
        return "no folder"
    return "yes" if (Path(str(folder_path)) / filename).is_file() else "no"
