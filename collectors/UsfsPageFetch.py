"""
Fetch a USFS catalog page the same way the collector does.

HTTP is tried first. When that fails, including the certificate errors common
on Windows, the collector's Playwright browser loads the page.
"""

from __future__ import annotations

from typing import Optional, Tuple

from collectors.UsfsPageDownloader import UsfsPageDownloader
from utils.Logger import Logger
from utils.url_utils import fetch_page_body


def fetch_usfs_page_body(
    url: str,
    page_downloader: UsfsPageDownloader,
    *,
    timeout: int = 60,
) -> Tuple[int, str, Optional[str], bool]:
    """
    Fetch USFS HTML, falling back to Playwright when HTTP fails.

    Args:
        url: Catalog or metadata page.
        page_downloader: Browser used when HTTP does not return a body.
        timeout: Seconds for each attempt.

    Returns:
        Status, HTML, content type, and whether the body is a logical 404.
    """
    status, body, content_type, logical_404 = fetch_page_body(url, timeout=timeout)
    if status == 200 and body:
        return status, body, content_type, logical_404
    Logger.warning(
        "HTTP fetch failed (status=%s) for %s; using Playwright browser",
        status,
        url,
    )
    return page_downloader.fetch_page_html(url, timeout=timeout)
