"""
Upload a refresh folder by archiving replaced files into a dated folder.

The current catalog files stay at the project top level. Each update creates
``YYYYMMDD_UpdateHistory``, moves the previous copy of a replaced file into
that folder, and puts ``Update History.txt`` there. Added files go to the
top level. Files the catalog dropped stay where they are.
"""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import Page

from upload.DataLumosDepositClient import DataLumosDepositClient
from upload.DataLumosFileUploader import files_to_upload
from upload.DepositFileUpload import DepositFileUpload
from upload.DepositFolderEdit import DepositFolderEdit
from upload.UploadIssueReporter import UploadIssueReporter
from utils.Logger import Logger
from utils.project_utils import get_field
from utils.refresh_history import HISTORY_NAME, update_history_folder_name


class RefreshFolderUpload:
    """Archive replaced files and upload one refresh folder."""

    def __init__(
        self,
        page: Page,
        token: str,
        reporter: UploadIssueReporter | None = None,
    ) -> None:
        """
        Args:
            page: Authenticated Playwright page.
            token: Deposit bearer token.
            reporter: Optional upload warning sink.
        """
        self._page = page
        self._token = token
        self._reporter = reporter
        self._client = DataLumosDepositClient(page, token=token)
        self._folders = DepositFolderEdit(self._client)
        self._files = DepositFileUpload(page, token, reporter=reporter)

    @property
    def token(self) -> str:
        """Bearer token after the upload calls."""
        return self._files.token or self._client.token

    def upload_project(self, project: dict, workspace_id: str, folder: Path) -> None:
        """
        Create the dated folder, archive replaced files, and upload the refresh set.

        Args:
            project: Refresh row, including ``refresh_collect_date``.
            workspace_id: Existing DataLumos id.
            folder: Local refresh folder.
        """
        self._client.ensure_deposit_page(self._reporter)
        archive = self._archive_path(project, workspace_id)
        local_files = files_to_upload(folder)
        top_names = self._folders.names(f"/datalumos/{workspace_id}", level="project")
        archived = self._folders.names(archive, level="folder")
        for path in local_files:
            if path.name == HISTORY_NAME:
                continue
            self._replace_or_add(workspace_id, archive, path, top_names, archived)
        self._upload_history(archive, local_files, archived)

    def archive_then_upload(
        self,
        project: dict,
        workspace_id: str,
        path: Path,
    ) -> None:
        """
        Move an existing top-level file aside, then upload ``path``.

        Args:
            project: Refresh row, including ``refresh_collect_date``.
            workspace_id: Existing DataLumos id.
            path: Local file to place at the project top level.
        """
        self._client.ensure_deposit_page(self._reporter)
        archive = self._archive_path(project, workspace_id)
        top_names = self._folders.names(f"/datalumos/{workspace_id}", level="project")
        archived = self._folders.names(archive, level="folder")
        self._replace_or_add(workspace_id, archive, path, top_names, archived)

    def _archive_path(self, project: dict, workspace_id: str) -> str:
        """Create the dated folder and return its path."""
        collect_date = get_field(project, "refresh_collect_date")
        if not collect_date:
            raise RuntimeError("Refresh upload is missing refresh_collect_date")
        folder_name = update_history_folder_name(collect_date)
        return self._folders.ensure_folder(f"/datalumos/{workspace_id}", folder_name)

    def _replace_or_add(
        self,
        workspace_id: str,
        archive: str,
        path: Path,
        top_names: set[str],
        archived: set[str],
    ) -> None:
        """Move the old top-level file when it is still there, then upload."""
        project_path = f"/datalumos/{workspace_id}"
        if path.name in top_names and path.name not in archived:
            self._folders.move_file(f"{project_path}/{path.name}", archive)
            Logger.info("Moved %s into the update history folder", path.name)
            top_names.discard(path.name)
            archived.add(path.name)
        if path.name in top_names:
            Logger.info("Refresh file is already at the top level: %s", path.name)
            return
        self._files.upload_files(workspace_id, [path])
        top_names.add(path.name)

    def _upload_history(
        self,
        archive: str,
        local_files: list[Path],
        archived: set[str],
    ) -> None:
        """Upload Update History.txt into the dated folder."""
        history = next((path for path in local_files if path.name == HISTORY_NAME), None)
        if history is None:
            raise RuntimeError("Refresh folder is missing Update History.txt")
        if HISTORY_NAME in archived:
            Logger.info("Update History.txt is already in the update folder")
            return
        workspace_id = archive.split("/")[2]
        self._files.upload_files(workspace_id, [history], resource=archive)
