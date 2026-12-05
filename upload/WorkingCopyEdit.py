"""
Deposit calls that change files and repeating metadata on an existing project.

Taken from ``deposit.min.js`` build 20261205-114943, loaded from the DataLumos
workspace after sign-in. File delete is ``DELETE /deletePath`` with the file's
``resourcePath``. A new upload of a file that is already present is still the
existing ``uploadRawFile`` call; this build has no separate replace endpoint.
Removing the file and uploading it again is how a changed file is sent.
Agency, investigator, and time-period rows are edited in place or deleted.
"""

from __future__ import annotations

from upload.DataLumosDepositClient import DataLumosDepositClient
from upload.deposit_page_request import DEPOSIT_SERVER, encode_query


class WorkingCopyEdit:
    """Edit files and repeating fields on a DataLumos project that already exists."""

    def __init__(self, client: DataLumosDepositClient) -> None:
        """
        Args:
            client: Authenticated deposit client for the workspace session.
        """
        self._client = client

    def delete_file(self, resource_path: str) -> None:
        """
        Delete one file or folder.

        Args:
            resource_path: ``resourcePath`` from the deposit file list,
                such as ``/datalumos/{id}/notes.csv``.
        """
        self._client.delete_path(resource_path)

    def delete_creator(
        self,
        path: str,
        name: str,
        creator_type: str,
        creator_id: str,
    ) -> None:
        """
        Remove one agency or investigator.

        Args:
            path: Project path ``/datalumos/{id}``.
            name: Attribute key (``dataId`` / dialog id prefix).
            creator_type: ``person`` or ``org``.
            creator_id: Fedora id from the stored person or organization.
        """
        url = (
            f"{DEPOSIT_SERVER}/deleteCreator?name={encode_query(name)}"
            f"&pk={encode_query(path)}"
            f"&creatorType={encode_query(creator_type)}"
            f"&creatorId={encode_query(creator_id)}"
        )
        self._client._call("GET", url)

    def delete_date_range(self, path: str, name: str, label: str, mode: str) -> None:
        """
        Remove one time period.

        Args:
            path: Project path ``/datalumos/{id}``.
            name: Attribute key (``dataId``).
            label: Control label sent as ``label``.
            mode: Attribute ``dataType`` sent as ``mode``.
        """
        url = (
            f"{DEPOSIT_SERVER}/deleteDateRange?name={encode_query(name)}"
            f"&pk={encode_query(path)}"
            f"&label={encode_query(label)}"
            f"&mode={encode_query(mode)}"
        )
        self._client._call("GET", url)

    def edit_person(
        self,
        path: str,
        index: int,
        data_id: str,
        name: str,
        first_name: str,
        last_name: str,
        affiliation: str = "",
    ) -> None:
        """
        Replace one investigator already stored on the project.

        Args:
            path: Project path.
            index: ``indexPos`` of that person in the form list.
            data_id: Attribute ``dataId``.
            name: Attribute key sent as ``name``.
            first_name: Given name.
            last_name: Family name.
            affiliation: Organization, omitted when empty.
        """
        display = f"{first_name} {last_name}".strip()
        url = (
            f"{DEPOSIT_SERVER}/editPerson?path={encode_query(path)}"
            f"&indexPos={index}&dataId={encode_query(data_id)}"
            f"&name={encode_query(name)}"
            f"&personFirstName={encode_query(first_name)}"
            f"&personLastName={encode_query(last_name)}"
            f"&personName={encode_query(display)}"
        )
        if affiliation:
            url += f"&personOrgName={encode_query(affiliation)}"
        self._client._call("POST", url, content_type="application/json")

    def edit_org(self, path: str, index: int, data_id: str, name: str, org_name: str) -> None:
        """
        Replace one agency already stored on the project.

        Args:
            path: Project path.
            index: ``indexPos`` of that organization.
            data_id: Attribute ``dataId``.
            name: Attribute key sent as ``name``.
            org_name: New organization name.
        """
        url = (
            f"{DEPOSIT_SERVER}/editOrg?path={encode_query(path)}"
            f"&indexPos={index}&dataId={encode_query(data_id)}"
            f"&name={encode_query(name)}&orgName={encode_query(org_name)}"
        )
        self._client._call("POST", url, content_type="application/json")

    def edit_date_range(
        self,
        path: str,
        index: int,
        start: str,
        end: str,
        label: str,
    ) -> None:
        """
        Replace one time period already stored on the project.

        Args:
            path: Project path.
            index: ``indexPos`` of that date range.
            start: Start date.
            end: End date.
            label: Control label (``dataType`` in the workspace script).
        """
        url = (
            f"{DEPOSIT_SERVER}/editDateRange?path={encode_query(path)}"
            f"&indexPos={index}"
            f"&startDate={encode_query(start)}&endDate={encode_query(end)}"
            f"&label={encode_query(label)}"
        )
        self._client._call("POST", url, content_type="application/json")
