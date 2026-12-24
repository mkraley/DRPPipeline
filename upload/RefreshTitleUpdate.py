"""
Post a changed catalog title during a refresh upload.

The deposit metadata form does not include the title. The title is edited
on the project header. A title that differs from what the pipeline last
published was edited by hand and is left in place.
"""

from __future__ import annotations

from typing import Any, Optional

from playwright.sync_api import Page

from upload.UploadIssueReporter import UploadIssueReporter
from utils.Args import Args
from utils.Logger import Logger
from utils.project_utils import get_field
from utils.title_utils import prepare_datalumos_title

_WORKSPACE_URL = "https://www.datalumos.org/datalumos/workspace"


class RefreshTitleUpdate:
    """Update the DataLumos title when a refresh changed it."""

    def __init__(self, page: Page) -> None:
        """
        Args:
            page: Authenticated Playwright page.
        """
        self._page = page

    def apply(
        self,
        workspace_id: str,
        project: dict[str, Any],
        published_title: str,
        reporter: Optional[UploadIssueReporter] = None,
    ) -> None:
        """
        Save the catalog title unless the DataLumos title was edited by hand.

        Args:
            workspace_id: Existing DataLumos id.
            project: Refresh row, already holding the new catalog title.
            published_title: Title the pipeline posted last time.
            reporter: Optional warning sink.
        """
        desired = prepare_datalumos_title(get_field(project, "title"))
        published = prepare_datalumos_title(published_title)
        if not desired or desired == published:
            return
        self._open_project(workspace_id)
        from upload.DataLumosFormFiller import DataLumosFormFiller

        filler = DataLumosFormFiller(
            self._page,
            timeout=Args.upload_timeout,
            reporter=reporter,
        )
        current = prepare_datalumos_title(filler.current_project_title())
        if current and current != published and current != desired:
            _warn_kept_title(reporter)
            return
        filler.update_project_title(get_field(project, "title"))
        Logger.info("Updated the DataLumos title")

    def _open_project(self, workspace_id: str) -> None:
        """Open the project page that holds the title editor."""
        url = (
            f"{_WORKSPACE_URL}?goToLevel=project&goToPath=/datalumos/{workspace_id}#"
        )
        self._page.goto(url, wait_until="domcontentloaded")


def _warn_kept_title(reporter: Optional[UploadIssueReporter]) -> None:
    """Warn that a hand-edited title was left in place."""
    message = (
        "Kept the hand-edited title on DataLumos; the catalog's new title "
        "was not posted. Merge it by hand."
    )
    if reporter is not None:
        reporter.warn(message)
    else:
        Logger.warning(message)
