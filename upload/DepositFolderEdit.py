"""
Create a DataLumos folder, list its files, and move a file into it.

Taken from ``deposit.min.js`` build 20261224. Create and move are GET calls.
A file upload into a folder uses that folder path as ``resourceId``.
"""

from __future__ import annotations

from typing import Any

from upload.DataLumosDepositClient import DataLumosDepositClient
from upload.deposit_page_request import DEPOSIT_SERVER, encode_query

_PAGE_LIMIT = 200


class DepositFolderEdit:
    """Folder create, list, and move on one DataLumos project."""

    def __init__(self, client: DataLumosDepositClient) -> None:
        """
        Args:
            client: Authenticated deposit client.
        """
        self._client = client

    def ensure_folder(self, project_path: str, folder_name: str) -> str:
        """
        Create ``folder_name`` under the project when it is missing.

        Args:
            project_path: ``/datalumos/{id}``.
            folder_name: Folder title, such as ``20261224_UpdateHistory``.

        Returns:
            The folder path ``/datalumos/{id}/{folder_name}``.
        """
        folder_path = f"{project_path}/{folder_name}"
        if folder_name in self.names(project_path, level="project"):
            return folder_path
        body = self._get(
            f"{DEPOSIT_SERVER}/createContainer?pk={encode_query(project_path)}"
            f"&name={encode_query(folder_name)}&type=folder"
        )
        _raise_if_error(body, f"create folder {folder_name}")
        return folder_path

    def move_file(self, file_path: str, folder_path: str) -> None:
        """
        Move one file into a folder.

        Args:
            file_path: Current ``resourcePath`` of the file.
            folder_path: Destination folder path.
        """
        body = self._get(
            f"{DEPOSIT_SERVER}/movePath?from={encode_query(file_path)}"
            f"&to={encode_query(folder_path)}"
        )
        _raise_if_error(body, f"move {file_path}")

    def names(self, path: str, *, level: str) -> set[str]:
        """Return file and folder titles at ``path``."""
        return {row["title"] for row in self.rows(path, level=level)}

    def rows(self, path: str, *, level: str) -> list[dict[str, str]]:
        """Return title and resource path for each row at ``path``."""
        found: list[dict[str, str]] = []
        offset = 0
        while True:
            body = self._get(
                f"{DEPOSIT_SERVER}/getResourcesPage?selectedPath={encode_query(path)}"
                f"&level={level}&offset={offset}&limit={_PAGE_LIMIT}"
            )
            page = _page_rows(body)
            found.extend(page)
            if len(page) < _PAGE_LIMIT:
                return found
            offset += _PAGE_LIMIT

    def _get(self, url: str) -> Any:
        """GET one deposit URL."""
        return self._client._call("GET", url)


def _page_rows(body: object) -> list[dict[str, str]]:
    """Read title and resourcePath from one getResourcesPage body."""
    records = body.get("pageRecords") if isinstance(body, dict) else None
    if not isinstance(records, list):
        return []
    rows: list[dict[str, str]] = []
    for item in records:
        if not isinstance(item, dict) or not item.get("title"):
            continue
        rows.append(
            {
                "title": str(item["title"]),
                "resourcePath": str(item.get("resourcePath") or ""),
            }
        )
    return rows


def _raise_if_error(body: object, action: str) -> None:
    """Raise when the deposit body reports an error."""
    if isinstance(body, dict) and (body.get("errorCode") or body.get("errorMessage")):
        message = body.get("errorMessage") or body.get("errorCode")
        raise RuntimeError(f"DataLumos could not {action}: {message}")
