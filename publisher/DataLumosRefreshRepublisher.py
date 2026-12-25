"""
Republish a project after ``collect --refresh`` and upload.

Selects uploaded rows that have ``refresh_collect_date``. Publishes the next
DataLumos version and sets the version title to ``V2 2026-12-24`` form.
The missing-file republisher stays on ``re-uploaded`` and ``added missing file``.
"""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Page

from publisher.DataLumosPublisher import VIEW_URL_TEMPLATE
from publisher.DataLumosRepublisher import DataLumosRepublisher
from publisher.refresh_republish_version import (
    next_refresh_version,
    refresh_version_title,
)
from storage import Storage
from utils.Errors import record_error
from utils.Logger import Logger
from utils.project_utils import get_field


class DataLumosRefreshRepublisher(DataLumosRepublisher):
    """Publish the next version of a project that finished a source refresh."""

    def __init__(self) -> None:
        """Initialize the refresh republisher. Version fields are set per project."""
        super().__init__()
        self._refresh_version = ""
        self._refresh_title = ""

    def run(self, drpid: int) -> None:
        """
        Publish the next version for one uploaded refresh project.

        Args:
            drpid: Project DRPID.
        """
        project = Storage.get(drpid)
        if project is None:
            super().run(drpid)
            return
        if not self._prepare_refresh_version(drpid, project):
            return
        super().run(drpid)

    def _prepare_refresh_version(self, drpid: int, project: dict[str, Any]) -> bool:
        """
        Compute the next version and title from the project row.

        Args:
            drpid: Project DRPID.
            project: Storage record.

        Returns:
            True when the version title is ready.
        """
        published_url = get_field(project, "published_url")
        collect_date = get_field(project, "refresh_collect_date")
        try:
            self._refresh_version = next_refresh_version(published_url)
            self._refresh_title = refresh_version_title(published_url, collect_date)
        except ValueError as exc:
            record_error(drpid, str(exc))
            return False
        Logger.info(
            "DRPID %s: refresh republish version %s title %r",
            drpid,
            self._refresh_version,
            self._refresh_title,
        )
        return True

    def _version_title(self) -> str | None:
        """Return the refresh version title, such as ``V2 2026-12-24``."""
        return self._refresh_title or None

    def _published_view_url(self, workspace_id: str) -> str:
        """
        Build the public view URL for the version this refresh publishes.

        Args:
            workspace_id: DataLumos project id.
        """
        return VIEW_URL_TEMPLATE.format(
            workspace_id=workspace_id, version=self._refresh_version
        )

    def _sheet_download_version(self) -> str:
        """Return the version segment written to the inventory sheet."""
        return self._refresh_version

    def _prepare_review_page(self, page: Page) -> None:
        """
        Fill Version Title on the re-publish review page.

        Args:
            page: Playwright page on the review/publish URL.
        """
        self._wait_for_busy(page)
        version_input = page.locator("#versionTitle")
        version_input.wait_for(state="visible", timeout=60000)
        version_input.fill(self._refresh_title)
        Logger.info("Set re-publish Version Title to %r", self._refresh_title)
