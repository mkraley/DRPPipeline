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
            "Implemented sources: usfs, epa, ssa."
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
    if key == "epa":
        from sourcing.EpaSourcing import AGENCY, OFFICE

        return _datagov_comparer(AGENCY, OFFICE)
    if key == "ssa":
        from check_source.DataGovCatalogRead import METADATA_KEYS
        from sourcing.SsaCandidateFetcher import AGENCY, OFFICE

        # SSA re-tagged its whole catalog; new keyword lists are not updates.
        keys = tuple(name for name in METADATA_KEYS if name != "keywords")
        return _datagov_comparer(AGENCY, OFFICE, keys)
    raise SourceComparerNotImplemented(key or "(none)")


def _datagov_comparer(agency: str, office: str, keys: tuple[str, ...] | None = None) -> Any:
    """Return the shared Data.gov comparer with the source's labels and fields."""
    from check_source.DataGovSourceCheck import DataGovSourceCheck

    if keys is None:
        return DataGovSourceCheck(agency=agency, office=office)
    return DataGovSourceCheck(agency=agency, office=office, metadata_keys=keys)
