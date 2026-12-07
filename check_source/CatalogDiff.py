"""
Compare stored project metadata and files with a fresh catalog listing.
"""

from __future__ import annotations

import re
from pathlib import Path

from check_source.ChangeReport import CatalogFile, ChangeReport
from collectors.PlannedFile import is_generated_sidecar
from storage.SourceSnapshotStore import SnapshotFile

_LABEL_RE = re.compile(
    r"^\s*[\d,]+(?:\.(\d+))?\s*(BYTES?|KB|MB|GB|TB|B)\s*$",
    re.IGNORECASE,
)
_LABEL_UNIT = {
    "B": 1,
    "KB": 1024,
    "MB": 1024**2,
    "GB": 1024**3,
    "TB": 1024**4,
}
PublishedValue = int | None | tuple[int | None, str]


def diff_catalog(
    stored_metadata: dict[str, str],
    fresh_metadata: dict[str, str],
    catalog_files: list[CatalogFile],
    published_files: dict[str, PublishedValue],
    snapshot: list[SnapshotFile],
    download_date: str,
) -> ChangeReport:
    """
    Build a change report from the catalog listing and the previous baseline.

    The first check, when ``snapshot`` is empty, compares file names to the
    DataLumos listing. A Content-Length may differ from a rounded label such
    as ``17.6 MB`` by up to half of that label's last digit. Later checks
    compare exact stored lengths. A modification date later than the baseline
    is a change even when the sizes agree.

    Args:
        stored_metadata: Metadata currently in the projects row.
        fresh_metadata: Metadata just read from the catalog.
        catalog_files: Publication files the catalog lists now.
        published_files: DataLumos file name to byte size. Missing size is None.
        snapshot: Catalog file list stored after the previous check.
        download_date: Original collection date, ``YYYY-MM-DD``.

    Returns:
        Differences to store and show. ``catalog_files`` is copied onto the report.
    """
    before, after = _metadata_changes(stored_metadata, fresh_metadata)
    added, changed, deleted, unverified = _file_changes(
        catalog_files, published_files, snapshot, download_date
    )
    return ChangeReport(
        metadata_before=before,
        metadata_after=after,
        added=added,
        changed=changed,
        deleted=deleted,
        unverified=unverified,
        catalog_files=list(catalog_files),
    )


def _metadata_changes(
    stored: dict[str, str],
    fresh: dict[str, str],
) -> tuple[dict[str, str], dict[str, str]]:
    """Return before/after text for fields the catalog actually produced."""
    before: dict[str, str] = {}
    after: dict[str, str] = {}
    for key, value in fresh.items():
        new_text = _text(value)
        old_text = _text(stored.get(key))
        if old_text == new_text:
            continue
        before[key] = old_text
        after[key] = new_text
    return before, after


def _file_changes(
    catalog_files: list[CatalogFile],
    published_files: dict[str, PublishedValue],
    snapshot: list[SnapshotFile],
    download_date: str,
) -> tuple[list[CatalogFile], list[CatalogFile], list[str], list[str]]:
    """Return added, changed, deleted, and unverified file names."""
    if snapshot:
        return _diff_against_snapshot(catalog_files, snapshot, download_date)
    return _diff_against_published(catalog_files, published_files, download_date)


def _diff_against_snapshot(
    catalog_files: list[CatalogFile],
    snapshot: list[SnapshotFile],
    download_date: str,
) -> tuple[list[CatalogFile], list[CatalogFile], list[str], list[str]]:
    """Compare this catalog list with the file list stored last time."""
    previous = {item.relative_path: item for item in snapshot}
    current = {item.relative_path: item for item in catalog_files}
    added = [item for name, item in current.items() if name not in previous]
    deleted = sorted(name for name in previous if name not in current)
    changed: list[CatalogFile] = []
    unverified: list[str] = []
    for name, item in current.items():
        prior = previous.get(name)
        if prior is None:
            continue
        if _snapshot_file_changed(item, prior, download_date):
            changed.append(_remember_prior(item, prior.size_bytes, prior, download_date))
        elif _snapshot_unverified(item, prior):
            unverified.append(name)
    return added, changed, deleted, unverified


def _snapshot_file_changed(
    item: CatalogFile,
    prior: SnapshotFile,
    download_date: str,
) -> bool:
    """Return True when the catalog reference differs from the stored snapshot."""
    if item.source_url != prior.source_url:
        return True
    if _size_differs(item, prior.size_bytes, ""):
        return True
    baseline = prior.last_modified or download_date
    return _modified_after(item.last_modified, baseline)


def _snapshot_unverified(item: CatalogFile, prior: SnapshotFile) -> bool:
    """Return True when neither listing has a size or modification time."""
    if not item.size_comparable:
        return False
    if item.size_bytes is not None or prior.size_bytes is not None:
        return False
    return not item.last_modified and not prior.last_modified


def _diff_against_published(
    catalog_files: list[CatalogFile],
    published_files: dict[str, PublishedValue],
    download_date: str,
) -> tuple[list[CatalogFile], list[CatalogFile], list[str], list[str]]:
    """First check: compare the catalog with the files on DataLumos."""
    current = {item.relative_path: item for item in catalog_files}
    added: list[CatalogFile] = []
    changed: list[CatalogFile] = []
    unverified: list[str] = []
    for item in catalog_files:
        if item.relative_path not in published_files:
            added.append(item)
            continue
        published_size, label = _published_parts(published_files[item.relative_path])
        if _published_file_changed(item, published_size, label, download_date):
            changed.append(_remember_published(item, published_size, download_date))
        elif _published_unverified(item, published_size):
            unverified.append(item.relative_path)
    deleted = sorted(
        name
        for name in published_files
        if name not in current and not is_generated_sidecar(Path(name))
    )
    return added, changed, deleted, unverified


def _published_file_changed(
    item: CatalogFile,
    published_size: int | None,
    label: str,
    download_date: str,
) -> bool:
    """Return True when a DataLumos file no longer matches the catalog."""
    if _size_differs(item, published_size, label):
        return True
    return _modified_after(item.last_modified, download_date)


def _published_parts(value: PublishedValue) -> tuple[int | None, str]:
    """Return parsed bytes and the display label, which may be empty."""
    if isinstance(value, tuple):
        size, label = value
        return size, label
    return value, ""


def _remember_published(
    item: CatalogFile,
    published_size: int | None,
    download_date: str,
) -> CatalogFile:
    """Copy a changed file with the DataLumos size and original download date."""
    return _with_comparison(item, published_size, download_date, "download")


def _remember_prior(
    item: CatalogFile,
    prior_size: int | None,
    prior: SnapshotFile,
    download_date: str,
) -> CatalogFile:
    """Copy a changed file with the previous snapshot size and date."""
    if prior.last_modified:
        return _with_comparison(item, prior_size, prior.last_modified, "previous")
    return _with_comparison(item, prior_size, download_date, "download")


def _with_comparison(
    item: CatalogFile,
    prior_size: int | None,
    prior_modified: str | None,
    baseline: str,
) -> CatalogFile:
    """Return a copy that remembers what this file was compared against."""
    return CatalogFile(
        relative_path=item.relative_path,
        source_url=item.source_url,
        size_bytes=item.size_bytes,
        last_modified=item.last_modified,
        size_comparable=item.size_comparable,
        prior_size_bytes=prior_size,
        prior_modified=prior_modified,
        modified_baseline=baseline,
    )


def _size_differs(item: CatalogFile, other_size: int | None, label: str) -> bool:
    """Return True when both sizes are known and the difference is outside the label."""
    if not item.size_comparable or item.size_bytes is None or other_size is None:
        return False
    if item.size_bytes == other_size:
        return False
    allowance = _label_half_step(label)
    if allowance is None:
        return True
    return abs(item.size_bytes - other_size) > allowance


def _label_half_step(label: str) -> float | None:
    """Return half of one unit in the label's last displayed digit, in bytes."""
    match = _LABEL_RE.match(label.strip())
    if match is None:
        return None
    decimals = match.group(1) or ""
    unit = match.group(2).upper()
    if unit.startswith("BYTE"):
        unit = "B"
    multiplier = _LABEL_UNIT[unit]
    step = multiplier / (10 ** len(decimals)) if decimals else float(multiplier)
    return step / 2


def _published_unverified(item: CatalogFile, published_size: int | None) -> bool:
    """Return True when the first check could not tell whether bytes changed."""
    if not item.size_comparable:
        return False
    if item.size_bytes is not None and published_size is not None:
        return False
    return item.last_modified is None


def _modified_after(modified: str | None, baseline: str | None) -> bool:
    """Return True when ``modified`` is a later calendar day than ``baseline``."""
    if not modified or not baseline:
        return False
    return modified[:10] > baseline[:10]


def _text(value: object) -> str:
    """Collapse whitespace so catalog spacing does not count as a change."""
    return " ".join(str(value or "").split())
