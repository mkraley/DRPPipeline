"""Collection-notes text posted to DataLumos."""

from __future__ import annotations


def collection_note_text(
    notes: str,
    download_date: str,
    updated_date: str = "",
) -> str:
    """
    Return collection notes with the download date and, on a refresh, the update date.

    Args:
        notes: Stored collection notes.
        download_date: Original download date, ``YYYY-MM-DD``.
        updated_date: Source-check date for a refresh, ``YYYY-MM-DD``.
    """
    parts: list[str] = []
    text = (notes or "").strip()
    if text:
        parts.append(text)
    if download_date:
        parts.append(f"(Downloaded {download_date})")
    if updated_date:
        parts.append(f"(Updated {updated_date})")
    return " ".join(parts)


def refresh_updated_date(project: dict) -> str:
    """
    Return the refresh update date, or empty when this row is not a refresh.

    Args:
        project: Projects row. A refresh status ends with ``- refresh``.
    """
    status = str(project.get("status") or "").strip()
    if not status.endswith("- refresh"):
        return ""
    checked = str(project.get("last_source_check") or "").strip()
    return checked[:10]
