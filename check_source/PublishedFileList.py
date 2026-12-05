"""
Read file names and sizes from a published DataLumos view.
"""

from __future__ import annotations

from upload.DataLumosBrowserSession import DataLumosBrowserSession
from utils.Args import Args
from verify.DatalumosViewFileStats import DatalumosViewFileStats, set_records_per_page


def published_file_sizes(session: DataLumosBrowserSession, view_url: str) -> dict[str, int | None]:
    """
    Open ``view_url`` and return each file name with its size in bytes.

    Args:
        session: Browser session that can open DataLumos.
        view_url: Public project view URL.

    Returns:
        File name to byte size. A size that did not parse is None.

    Raises:
        RuntimeError: When the view page cannot be read.
    """
    page = session.ensure_browser()
    session.ensure_authenticated()
    response = page.goto(
        view_url,
        wait_until="domcontentloaded",
        timeout=int(getattr(Args, "upload_timeout", 120000) or 120000),
    )
    if response is not None and response.status >= 400:
        raise RuntimeError(f"DataLumos view returned HTTP {response.status}: {view_url}")
    page.wait_for_load_state("networkidle", timeout=120000)
    set_records_per_page(page)
    stats = DatalumosViewFileStats.from_page(page)
    if stats.error:
        raise RuntimeError(f"Could not read DataLumos files ({stats.error}): {view_url}")
    return dict(stats.file_bytes)
