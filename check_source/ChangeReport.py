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
        lines.extend(_file_lines("Changed", [item.relative_path for item in self.changed]))
        lines.extend(_metadata_lines(self.metadata_before, self.metadata_after))
        return "\n".join(lines).rstrip() + "\n"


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


def _file_lines(label: str, names: list[str]) -> list[str]:
    """Format one file section, omitting it when empty."""
    if not names:
        return []
    lines = [f"{label}:"]
    lines.extend(f"  {name}" for name in names)
    lines.append("")
    return lines
