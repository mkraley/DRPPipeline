"""
Create a DataLumos project and post its metadata through the deposit API.

Production uploads use this path. It does not write a request log and does
not prefix the title. File bytes still go through the project page.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from playwright.sync_api import Page

from upload.DataLumosDepositClient import DataLumosDepositClient
from upload.DepositMetadata import DepositMetadata, metadata_from_project
from upload.DepositMetadataWriter import DepositMetadataWriter
from upload.HandEditGuard import published_value, refresh_baseline
from upload.UploadIssueReporter import UploadIssueReporter
from utils.Logger import Logger
from utils.project_utils import get_field
from utils.title_utils import normalize_inventory_title


class DepositProjectUpload:
    """Create one project and post its metadata without the workspace form."""

    def __init__(self, page: Page, token: str = "") -> None:
        """
        Args:
            page: Authenticated Playwright page.
            token: Bearer token already read for this browser session.
        """
        self._page = page
        self._token = token
        self._deposit: DataLumosDepositClient | None = None

    @property
    def token(self) -> str:
        """Bearer token after create, empty when the server rejected it."""
        if self._deposit is None:
            return self._token
        return self._deposit.token

    def create(
        self,
        project: dict[str, Any],
        reporter: Optional[UploadIssueReporter] = None,
    ) -> str:
        """
        Create the project and return its numeric workspace id.

        The id is available before metadata is posted, so the caller can store
        it if a later field fails.
        """
        metadata = metadata_from_project(project)
        _warn_if_title_truncated(project, metadata.title, reporter)
        path = self._client(reporter).create_project(metadata.title)
        return _workspace_id(path)

    def fill(
        self,
        workspace_id: str,
        project: dict[str, Any],
        reporter: Optional[UploadIssueReporter] = None,
    ) -> None:
        """
        Post metadata for a project created by :meth:`create`.

        A refresh keeps text fields that were edited by hand on DataLumos and
        warns when the catalog changed one of them.
        """
        metadata = metadata_from_project(project)
        baseline = refresh_baseline(project)
        published = (
            metadata_from_project(baseline, stamp_update=False)
            if baseline is not None
            else None
        )
        kept = DepositMetadataWriter(self._client()).fill_metadata(
            f"/datalumos/{workspace_id}",
            metadata,
            published,
        )
        if published is not None:
            _report_kept_fields(kept, metadata, published, reporter)
            from upload.RefreshTitleUpdate import RefreshTitleUpdate

            RefreshTitleUpdate(self._page).apply(
                workspace_id,
                project,
                published.title,
                reporter,
            )

    def _client(self, reporter: Optional[UploadIssueReporter] = None) -> DataLumosDepositClient:
        """Return the page client, opening the workspace on first use."""
        if self._deposit is None:
            self._deposit = DataLumosDepositClient(
                self._page,
                log_path=None,
                token=self._token,
            )
            self._deposit.ensure_deposit_page(reporter)
        return self._deposit


def _report_kept_fields(
    kept: set[str],
    metadata: DepositMetadata,
    published: DepositMetadata,
    reporter: Optional[UploadIssueReporter],
) -> None:
    """Warn for each hand-edited field the catalog also changed; log the rest."""
    for field in sorted(kept):
        if _catalog_value(metadata, field) == _catalog_value(published, field):
            Logger.info("Kept the hand-edited %s on DataLumos", field)
            continue
        message = (
            f"Kept the hand-edited {field} on DataLumos; the catalog's new {field} "
            f"was not posted. Merge it by hand."
        )
        if reporter is not None:
            reporter.warn(message)
        else:
            Logger.warning(message)


def _catalog_value(metadata: DepositMetadata, field: str) -> str:
    """Return a field value without the refresh update stamp."""
    value = published_value(metadata, field)
    if field == "notes":
        return re.sub(r"\s*\(Updated \d{4}-\d{2}-\d{2}\)", "", value)
    return value


def _workspace_id(path: str) -> str:
    """Read the numeric id from a ``/datalumos/{id}`` path."""
    match = re.search(r"/datalumos/(\d+)", path)
    if not match:
        raise RuntimeError(f"createProject did not return a workspace id: {path}")
    return match.group(1)


def _warn_if_title_truncated(
    project: dict[str, Any],
    written: str,
    reporter: Optional[UploadIssueReporter],
) -> None:
    """Record the same truncation warning the form filler records."""
    if reporter is None:
        return
    raw = get_field(project, "title")
    normalized = " ".join(normalize_inventory_title(raw).split())
    if len(written) < len(normalized):
        reporter.warn(
            f"Title truncated from {len(' '.join(raw.split()))} to "
            f"{len(written)} characters for DataLumos limit"
        )
