"""
Shared result of comparing one published project to its catalog.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CatalogFile:
    """One file the catalog currently references."""

    relative_path: str
    source_url: str
    size_bytes: int | None = None
    last_modified: str | None = None
    size_comparable: bool = True
    prior_size_bytes: int | None = None
    prior_modified: str | None = None
    modified_baseline: str = "download"


@dataclass
class ChangeReport:
    """Metadata and file differences for one source check."""

    page_gone: bool = False
    unavailable_reason: str = ""
    metadata_before: dict[str, str] = field(default_factory=dict)
    metadata_after: dict[str, str] = field(default_factory=dict)
    added: list[CatalogFile] = field(default_factory=list)
    changed: list[CatalogFile] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    unverified: list[str] = field(default_factory=list)
    catalog_files: list[CatalogFile] = field(default_factory=list)
    # Links that may be web pages or files; listed for review, never downloaded.
    unclassified_links: list[str] = field(default_factory=list)

    def has_changes(self) -> bool:
        """Return True when this check should move the project forward."""
        if self.page_gone:
            return True
        if self.metadata_before or self.added or self.changed or self.deleted:
            return True
        return False

    def history_section(self, version: str, checked_at: str) -> str:
        """
        Return one block appended to ``Update History.txt``.

        Args:
            version: DataLumos version this check will become, such as ``V2``.
            checked_at: Check time, ``YYYY-MM-DD HH:MM:SS``. The date is used.
        """
        header = f"Changes in {version} {checked_at[:10]}"
        if self.page_gone:
            reason = self.unavailable_reason or "catalog page unavailable"
            return f"{header}\nCatalog page unavailable: {reason}\n"
        lines = [header, ""]
        lines.extend(_file_lines("Added", [item.relative_path for item in self.added]))
        lines.extend(_file_lines("Deleted", self.deleted))
        lines.extend(_changed_lines(self.changed))
        lines.extend(_metadata_lines(self.metadata_before, self.metadata_after))
        lines.extend(_file_lines("Links not checked (no file type, no server answer)", self.unclassified_links))
        return "\n".join(lines).rstrip() + "\n"

    def change_notes(self) -> list[str]:
        """Return one log line per changed file, with size and date comparisons."""
        notes: list[str] = []
        for item in self.changed:
            details = _change_details(item)
            if details:
                notes.append(f"{item.relative_path}: {'; '.join(details)}")
            else:
                notes.append(item.relative_path)
        return notes


def _metadata_lines(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """Format metadata fields that differ."""
    lines: list[str] = []
    for key in sorted(before):
        lines.append(f"Metadata {key}:")
        lines.append(f"  was: {before[key]}")
        lines.append(f"  now: {after.get(key, '')}")
    if lines:
        lines.append("")
    return lines


def _changed_lines(items: list[CatalogFile]) -> list[str]:
    """Format changed files with the size and date comparison that flagged them."""
    if not items:
        return []
    lines = ["Changed:"]
    for item in items:
        lines.append(f"  {item.relative_path}")
        lines.extend(f"    {detail}" for detail in _change_details(item))
    lines.append("")
    return lines


def _change_details(item: CatalogFile) -> list[str]:
    """Return the length and modification-date sentences for one changed file."""
    details: list[str] = []
    if (
        item.size_comparable
        and item.size_bytes is not None
        and item.prior_size_bytes is not None
        and item.size_bytes != item.prior_size_bytes
    ):
        details.append(f"length changed from {item.prior_size_bytes} to {item.size_bytes}")
    if _date_is_later(item.last_modified, item.prior_modified):
        label = "previous mod date" if item.modified_baseline == "previous" else "last download date"
        details.append(
            f"mod date was {item.last_modified[:10]} vs {label} of {item.prior_modified[:10]}"
        )
    return details


def _date_is_later(modified: str | None, baseline: str | None) -> bool:
    """Return True when both dates are present and the file date is later."""
    if not modified or not baseline:
        return False
    return modified[:10] > baseline[:10]


def _file_lines(label: str, names: list[str]) -> list[str]:
    """Format one file section, omitting it when empty."""
    if not names:
        return []
    lines = [f"{label}:"]
    lines.extend(f"  {name}" for name in names)
    lines.append("")
    return lines
