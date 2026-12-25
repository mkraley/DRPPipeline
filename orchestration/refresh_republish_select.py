"""Select uploaded refresh rows for ``republish --refresh`` and skip them on publish."""

from __future__ import annotations

from typing import Any


def has_refresh_collect_date(project: dict[str, Any]) -> bool:
    """
    Return True when the row finished a refresh collect.

    Args:
        project: Project record.
    """
    return bool(str(project.get("refresh_collect_date") or "").strip())


def refresh_uploaded_projects(projects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Keep uploaded rows that have a refresh collect date.

    Args:
        projects: Candidate uploaded or uploaded-error rows.
    """
    return [project for project in projects if has_refresh_collect_date(project)]


def first_publish_projects(projects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Drop refresh rows so ``publish`` only sees a first upload.

    Args:
        projects: Candidate uploaded rows.
    """
    return [project for project in projects if not has_refresh_collect_date(project)]
