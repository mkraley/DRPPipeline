"""
Resolve the source comparer for ``check_source``.
"""

from __future__ import annotations

from typing import Any

from utils.Args import Args


class SourceComparerNotImplemented(Exception):
    """``check_source`` has no comparer for this pipeline source yet."""

    def __init__(self, source: str) -> None:
        """
        Args:
            source: Configured source key.
        """
        self.source = source
        super().__init__(
            f"check_source has no comparer for source {source!r}. "
            "This slice implements usfs only."
        )


def create_comparer(source: str | None = None) -> Any:
    """
    Return the comparer for the active source.

    Args:
        source: Source key. Defaults to ``Args.source``.

    Returns:
        Comparer with a ``compare`` method.

    Raises:
        SourceComparerNotImplemented: When that source is not implemented.
    """
    key = source if source is not None else getattr(Args, "source", None)
    key = str(key or "").strip().lower()
    if key == "usfs":
        from check_source.UsfsSourceCheck import UsfsSourceCheck

        return UsfsSourceCheck()
    raise SourceComparerNotImplemented(key or "(none)")
