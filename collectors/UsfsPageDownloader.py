"""Playwright helper to render USFS web pages as PDF."""

from __future__ import annotations

import base64
import inspect
from contextlib import suppress
from pathlib import Path
from typing import Any, Optional, Tuple
from urllib.parse import unquote, urlparse

from collectors.BoundedEvaluate import evaluate_with_timeout
from collectors.ContentLengthProbe import ContentLengthProbe
from collectors.InaccessibleDownloads import access_error_for_status
from collectors.HubLandingPage import metadata_page_url, open_real_landing_page
from collectors.PageExpandForPdf import expand_read_more_and_load_more
from collectors.PageUnclipForPdf import unclip_overflow_for_pdf
from collectors.PlaywrightSession import PlaywrightSession
from utils.Logger import Logger
from utils.file_utils import sanitize_filename
from utils.http_dates import last_modified_date
from utils.url_utils import _fetch_html_with_playwright_page

_NAVIGATION_WAIT = "commit"
_NAVIGATION_TIMEOUT_MS = 30000
_SETTLE_MS = 3000
_SPA_SETTLE_MS = 10000
_SPA_NETWORK_IDLE_TIMEOUT_MS = 30000
_LOAD_TIMEOUT_MS = 35000
_PRINT_TIMEOUT_MS = 90000
_ACTION_TIMEOUT_MS = 3000
_PDF_PRINT_TIMEOUT_MS = 120000
_FILE_DOWNLOAD_TIMEOUT_MS = 600 * 1000
_CONTENT_LENGTH_TIMEOUT_MS = 30_000
_INLINE_DOCUMENT_SUFFIXES = frozenset({".xml", ".json", ".txt", ".csv"})
_PDF_MARGINS = {"top": "0.5in", "right": "0.5in", "bottom": "0.5in", "left": "0.5in"}
_OVERLAY_DISMISS_SELECTORS = (
    "button:has-text('Accept')",
    "button:has-text('Agree')",
    "button:has-text('Got it')",
    "button:has-text('OK')",
    "[aria-label='Close']",
    "button.close",
    ".esri-popup__button--close",
)
_OVERLAY_HIDE_SELECTORS = (
    ".esri-popup",
    "[role='dialog']",
    "calcite-modal",
    "calcite-alert",
    "calcite-sheet",
    "#onetrust-banner-sdk",
    ".onetrust-pc-dark-filter",
)


def _stop_page_loading(page: Any) -> None:
    """Tell Chromium the document has finished loading.

    Print and page scripts wait while any request is open. This is a browser
    command, so it returns while the page itself is busy.
    """
    with suppress(Exception):
        session = page.context.new_cdp_session(page)
        try:
            session.send("Page.stopLoading")
        finally:
            session.detach()


def _wait_for_page_text(page: Any) -> None:
    """Wait until the page has readable text.

    Stopping the load before that leaves a blank PDF. A map on this page
    keeps a request open, so the wait is a few short checks, not network idle.
    """
    for _ in range(12):
        try:
            length = int(
                evaluate_with_timeout(
                    page,
                    "() => (document.body && document.body.innerText || '').length",
                    timeout_ms=5000,
                )
                or 0
            )
        except Exception:
            length = 0
        if length > 400:
            return
        with suppress(Exception):
            page.wait_for_timeout(1000)


def _print_pdf(page: Any, pdf_path: Path, **options: Any) -> None:
    """Write a PDF, giving Chromium's print call a deadline.

    The public ``page.pdf`` call does not send a timeout, so a page that never
    finishes loading waits until the browser is closed.
    """
    if not _pdf_accepts_timeout(page):
        public = dict(options)
        if "printBackground" in public:
            public["print_background"] = public.pop("printBackground")
        page.pdf(path=str(pdf_path), **public)
        return
    encoded = page._sync(
        page._impl_obj._channel.send(
            "pdf",
            lambda _timeout: _PDF_PRINT_TIMEOUT_MS,
            options,
        )
    )
    pdf_path.write_bytes(base64.b64decode(encoded))


def _pdf_accepts_timeout(page: Any) -> bool:
    """Return True when ``page`` is a real Playwright page with an async channel."""
    channel = getattr(getattr(page, "_impl_obj", None), "_channel", None)
    send = getattr(channel, "send", None)
    return inspect.iscoroutinefunction(send) and callable(getattr(page, "_sync", None))


def _download_from_navigation(page: Any, url: str) -> Any | None:
    """
    Return the download started by navigating to ``url``.

    A committed navigation (HTTP 403 HTML, for example) is not a download.
    Waiting on ``expect_download`` in that case blocks until the full timeout
    and delays the HTTP fallback.
    """
    captured: list[Any] = []

    def capture(download: Any) -> None:
        """Store a download event so navigation can return it."""
        captured.append(download)

    # Playwright wraps the handler with setattr. list.append is a builtin
    # method and cannot take that attribute, so the download never starts.
    page.on("download", capture)
    response = _goto_for_download(page, url)
    if captured:
        return captured[0]
    if response is not None:
        Logger.warning(
            "Playwright navigation did not download %s (HTTP %s)",
            url,
            getattr(response, "status", None),
        )
        return None
    return page.wait_for_event("download", timeout=_FILE_DOWNLOAD_TIMEOUT_MS)


def _goto_for_download(page: Any, url: str) -> Any | None:
    """Navigate to ``url``. Return None when Chromium starts a download."""
    try:
        return page.goto(url, wait_until="commit", timeout=_FILE_DOWNLOAD_TIMEOUT_MS)
    except Exception as exc:
        if "Download is starting" not in str(exc):
            raise
        return None


def _save_browser_download(download: Any, destination_path: Path) -> Tuple[int, bool]:
    """Write ``download`` to ``destination_path`` and return its size."""
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    download.save_as(str(destination_path))
    if destination_path.is_file():
        size = destination_path.stat().st_size
        return size, size > 0
    return 0, False


def _is_inline_document_url(url: str) -> bool:
    """
    Return True when Chromium is likely to render the URL as a page.

    XML/JSON/TXT/CSV are often served with a document Content-Type, so
    ``expect_download`` never fires.
    """
    suffix = Path(unquote(urlparse(url).path)).suffix.lower()
    return suffix in _INLINE_DOCUMENT_SUFFIXES


def _serve_document_html(page: Any, url: str, html: str) -> None:
    """Answer the document request with ``html`` and let every asset load."""
    target = _document_key(url)

    def fulfill(route: Any) -> None:
        request = route.request
        if request.resource_type == "document" and _document_key(request.url) == target:
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
            return
        route.continue_()

    page.route("**/*", fulfill)


def _document_key(url: str) -> str:
    """Return a URL without its query or fragment, for document matching."""
    return url.split("#", 1)[0].split("?", 1)[0].rstrip("/")


def _unique_pdf_path(path: Path) -> Path:
    """Return ``path``, or ``stem_2.pdf`` / ``stem_3.pdf`` if it already exists."""
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    index = 2
    while True:
        candidate = path.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
        index += 1


class UsfsPageDownloader:
    """Render USFS catalog pages in Chromium and save as PDF."""

    def __init__(self, headless: bool = True) -> None:
        """
        Initialize the page downloader.

        Args:
            headless: Launch Chromium headless when True.
        """
        self._session = PlaywrightSession(headless=headless)

    def fetch_page_html(
        self, url: str, timeout: int = 60
    ) -> Tuple[int, str, Optional[str], bool]:
        """
        Fetch page HTML via Playwright (same return shape as ``fetch_page_body``).

        Reuses the collector's Chromium session when HTTP/curl fetch fails.
        """
        if not self._ensure_browser():
            return -1, "", None, False
        page = self._session.new_page()
        if page is None:
            return -1, "", None, False
        try:
            page.set_default_timeout(timeout * 1000)
            return _fetch_html_with_playwright_page(page, url, timeout)
        finally:
            with suppress(Exception):
                page.close()

    def download_file(self, url: str, destination_path: Path) -> Tuple[int, bool]:
        """
        Download a file via Playwright or Chrome Range chunks.

        ROSA P uses Chrome-impersonated Range downloads (Akamai blocks plain
        HTTP and truncates long single-stream browser transfers). XML/JSON
        and similar documents are fetched with the browser request API
        because Chromium renders them instead of firing a download event.
        A navigation that commits (for example HTTP 403 HTML) is not a
        download and returns immediately so the caller can use HTTP.
        """
        from utils.ChromeRangeDownload import (
            download_via_chrome_ranges,
            requires_chrome_range_download,
        )

        if requires_chrome_range_download(url):
            return download_via_chrome_ranges(url, destination_path)
        if _is_inline_document_url(url):
            return self._download_via_api_request(url, destination_path)
        return self._download_via_browser_event(url, destination_path)

    def _download_via_api_request(
        self, url: str, destination_path: Path
    ) -> Tuple[int, bool]:
        """
        Stream CSV/XML/JSON/TXT to disk (do not buffer the whole body).

        Socrata ``export.csv`` / ``query.xml`` responses are often hundreds of MB
        with no useful Content-Length. Playwright ``response.body()`` loads the
        entire payload into memory and hangs or fails; streaming via requests
        matches browser download behavior.
        """
        import requests

        from utils.download_with_progress import download_via_url

        timeout_sec = max(_FILE_DOWNLOAD_TIMEOUT_MS // 1000, 60)
        try:
            written, ok = download_via_url(
                url,
                destination_path,
                progress_interval_mb=50.0,
                resume=True,
                timeout_sec=timeout_sec,
            )
            if ok and written > 0:
                return written, True
        except requests.HTTPError as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (401, 403):
                Logger.info(
                    "Streaming download got HTTP %s for %s; trying Playwright GET",
                    status,
                    url,
                )
                return self._download_via_playwright_body(url, destination_path)
            Logger.error("Streaming download HTTP error for %s: %s", url, exc)
            return 0, False
        except Exception as exc:
            Logger.error("Streaming download failed for %s: %s", url, exc)
            return 0, False
        # Empty/failed stream: fall back for small auth-walled documents.
        return self._download_via_playwright_body(url, destination_path)

    def _download_via_playwright_body(
        self, url: str, destination_path: Path
    ) -> Tuple[int, bool]:
        """GET the URL through Playwright and write the full response body."""
        if not self._restart_browser():
            return 0, False
        page = self._session.new_page()
        if page is None:
            return 0, False
        try:
            response = page.request.get(url, timeout=_FILE_DOWNLOAD_TIMEOUT_MS)
            if not response.ok:
                Logger.error(
                    "Playwright GET failed: %s - HTTP %s", url, response.status
                )
                return 0, False
            body = response.body()
            if not body:
                Logger.error("Playwright GET returned an empty body: %s", url)
                return 0, False
            destination_path.parent.mkdir(parents=True, exist_ok=True)
            destination_path.write_bytes(body)
            return len(body), True
        except Exception as exc:
            Logger.error("Playwright GET failed: %s - %s", url, exc)
            return 0, False
        finally:
            with suppress(Exception):
                page.close()

    def _download_via_browser_event(
        self, url: str, destination_path: Path
    ) -> Tuple[int, bool]:
        """Save a browser download event triggered by navigating to ``url``."""
        if not self._restart_browser():
            return 0, False
        page = self._session.new_page()
        if page is None:
            return 0, False
        try:
            page.set_default_timeout(_FILE_DOWNLOAD_TIMEOUT_MS)
            download = _download_from_navigation(page, url)
            if download is None:
                return 0, False
            return _save_browser_download(download, destination_path)
        except Exception as exc:
            Logger.error("Playwright download failed: %s - %s", url, exc)
            return 0, False
        finally:
            with suppress(Exception):
                page.close()

    def probe_download(self, url: str) -> ContentLengthProbe:
        """
        Probe a download URL for Content-Length and accessibility.

        ROSA P uses Chrome-impersonated HEAD (Playwright API requests get 403).
        HTTP 401/403/404/410 set ``access_error`` so callers do not treat the
        file as unknown-size / xlarge.
        """
        from utils.ChromeRangeDownload import (
            probe_download,
            requires_chrome_range_download,
        )

        if requires_chrome_range_download(url):
            return probe_download(url)

        if not self._ensure_browser():
            return ContentLengthProbe()
        page = self._session.new_page()
        if page is None:
            return ContentLengthProbe()
        try:
            response = page.request.head(url, timeout=_CONTENT_LENGTH_TIMEOUT_MS)
            status = int(getattr(response, "status", 0) or 0)
            access_error = access_error_for_status(status)
            if access_error:
                return ContentLengthProbe(access_error=access_error)
            if not response.ok:
                return ContentLengthProbe()
            content_length = response.headers.get("content-length")
            return ContentLengthProbe(
                size_bytes=int(content_length) if content_length else None,
                content_type=response.headers.get("content-type") or None,
                last_modified=last_modified_date(response.headers.get("last-modified")),
            )
        except (TypeError, ValueError, OSError) as exc:
            Logger.debug("Content-Length probe failed for %s: %s", url, exc)
            return ContentLengthProbe()
        finally:
            with suppress(Exception):
                page.close()

    def fetch_content_length(self, url: str) -> int | None:
        """
        Return Content-Length for a URL when the server reports it.

        Prefer ``probe_download`` when access errors must be distinguished from
        unknown size.
        """
        return self.probe_download(url).size_bytes

    def url_to_pdf(
        self,
        url: str,
        pdf_path: Path,
        *,
        open_details_selector: str | None = None,
        spa_ready: bool = False,
        follow_full_details: bool = False,
        metadata_pdf_path: Path | None = None,
    ) -> bool:
        """
        Navigate to ``url`` and write a PDF to ``pdf_path``.

        Args:
            url: Page to print.
            pdf_path: Destination PDF.
            open_details_selector: Optional element whose ``<details>`` ancestor opens.
            spa_ready: When True, wait for SPA content, expand Load more and
                down arrows, and print with screen media.
            follow_full_details: When True, click ``View Full Details`` before
                expanding and printing.
            metadata_pdf_path: When set, also print a View All Metadata link
                from the prepared page.
        """
        return (
            self._render_pdf(
                url,
                pdf_path,
                open_details_selector,
                spa_ready=spa_ready,
                follow_full_details=follow_full_details,
                metadata_pdf_path=metadata_pdf_path,
            )
            is not None
        )

    def url_to_titled_pdf(
        self,
        url: str,
        dest_dir: Path,
        fallback_stem: str = "page",
        *,
        spa_ready: bool = False,
    ) -> Path | None:
        """
        Render ``url`` to a PDF named from the document ``<title>``.

        Args:
            url: Page to print.
            dest_dir: Folder that receives the PDF.
            fallback_stem: Filename stem when the page has no title.
            spa_ready: When True, wait for SPA content, use screen media, and
                dismiss common overlays before printing (ArcGIS Hub/item pages).

        Returns:
            Path of the written PDF, or None on failure.
        """
        if not self._ensure_browser():
            return None
        page = self._session.new_page()
        if page is None:
            return None
        try:
            self._prepare_page_for_pdf(page, url, spa_ready=spa_ready)
            stem = sanitize_filename(str(page.title() or "").strip())
            if stem == "Untitled":
                stem = sanitize_filename(fallback_stem)
            filename = stem if stem.lower().endswith(".pdf") else f"{stem}.pdf"
            dest_dir.mkdir(parents=True, exist_ok=True)
            pdf_path = _unique_pdf_path(dest_dir / filename)
            return self._write_page_pdf(page, pdf_path, spa_ready=spa_ready)
        except Exception as exc:
            Logger.warning("Failed to render titled PDF from %s: %s", url, exc)
            return None
        finally:
            with suppress(Exception):
                page.close()

    def html_file_to_pdf(self, html_path: Path, pdf_path: Path) -> bool:
        """Open a local HTML file in Chromium and write a PDF."""
        if not self._ensure_browser():
            return False
        page = self._session.new_page()
        if page is None:
            return False
        try:
            page.set_default_timeout(_PRINT_TIMEOUT_MS)
            page.goto(html_path.resolve().as_uri(), wait_until="load", timeout=_LOAD_TIMEOUT_MS)
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            page.pdf(path=str(pdf_path), format="A4", print_background=True)
            return pdf_path.is_file() and pdf_path.stat().st_size > 0
        except Exception as exc:
            Logger.error("Failed to convert HTML to PDF (%s): %s", html_path, exc)
            return False
        finally:
            with suppress(Exception):
                page.close()

    def url_html_to_pdf(self, url: str, html: str, pdf_path: Path) -> bool:
        """
        Print ``url`` using ``html`` as the document.

        Stylesheets, scripts, and images still load from their own addresses.
        """
        if not self._ensure_browser():
            return False
        page = self._session.new_page()
        if page is None:
            return False
        try:
            page.set_default_timeout(_PRINT_TIMEOUT_MS)
            _serve_document_html(page, url, html)
            page.goto(url, wait_until="load", timeout=_LOAD_TIMEOUT_MS)
            page.wait_for_timeout(_SETTLE_MS)
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            return self._write_page_pdf(page, pdf_path) is not None
        except Exception as exc:
            Logger.error("Failed to render HTML for %s: %s", url, exc)
            return False
        finally:
            with suppress(Exception):
                page.close()

    def close(self) -> None:
        """Release Playwright resources."""
        self._session.close()

    def _render_pdf(
        self,
        url: str,
        pdf_path: Path,
        open_details_selector: str | None,
        *,
        spa_ready: bool = False,
        follow_full_details: bool = False,
        metadata_pdf_path: Path | None = None,
    ) -> Path | None:
        """Navigate, expand the page, and print to PDF."""
        if not self._ensure_browser():
            return None
        page = self._session.new_page()
        if page is None:
            return None
        try:
            self._prepare_page_for_pdf(
                page,
                url,
                open_details_selector,
                spa_ready=spa_ready,
                follow_full_details=follow_full_details,
            )
            metadata_url = metadata_page_url(page) if metadata_pdf_path else None
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            written = self._write_page_pdf(page, pdf_path, spa_ready=spa_ready)
            if written is not None and metadata_url and metadata_pdf_path:
                self._write_metadata_pdf(page, metadata_url, metadata_pdf_path)
            return written
        except Exception as exc:
            Logger.error("Failed to render PDF from %s: %s", url, exc)
            return None
        finally:
            with suppress(Exception):
                page.close()

    def _write_metadata_pdf(self, page: Any, url: str, pdf_path: Path) -> None:
        """Print the View All Metadata page. A failure leaves the landing PDF."""
        try:
            self._goto_for_pdf(page, url, spa_ready=False)
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            if self._write_page_pdf(page, pdf_path) is None:
                Logger.warning("Failed to save View All Metadata PDF")
                return
            Logger.info("Saved %s", pdf_path.name)
        except Exception as exc:
            Logger.warning("Failed to save View All Metadata PDF: %s", exc)

    def _prepare_page_for_pdf(
        self,
        page: Any,
        url: str,
        open_details_selector: str | None = None,
        *,
        spa_ready: bool = False,
        follow_full_details: bool = False,
    ) -> None:
        """Load ``url`` and expand a ``<details>`` section when requested."""
        Logger.info("Loading %s for PDF", url)
        page.set_default_timeout(_ACTION_TIMEOUT_MS)
        self._goto_for_pdf(page, url, spa_ready=spa_ready)
        if spa_ready:
            self._dismiss_page_overlays(page)
            if follow_full_details:
                Logger.info("Opening full details for PDF")
                open_real_landing_page(page)
                self._dismiss_page_overlays(page)
            _wait_for_page_text(page)
            Logger.info("Expanding page for PDF")
            expand_read_more_and_load_more(page)
        if open_details_selector:
            self._open_closest_details(page, open_details_selector)
            expand_read_more_and_load_more(page)

    def _goto_for_pdf(self, page: Any, url: str, *, spa_ready: bool) -> None:
        """Open ``url`` and wait for a static page or a Hub SPA."""
        wait_until = "domcontentloaded" if spa_ready else _NAVIGATION_WAIT
        nav_timeout = 90000 if spa_ready else _NAVIGATION_TIMEOUT_MS
        page.goto(url, wait_until=wait_until, timeout=nav_timeout)
        page.wait_for_timeout(_SPA_SETTLE_MS if spa_ready else _SETTLE_MS)
        with suppress(Exception):
            page.wait_for_load_state("load", timeout=_LOAD_TIMEOUT_MS)
        if not spa_ready:
            return
        with suppress(Exception):
            page.wait_for_load_state(
                "networkidle",
                timeout=_SPA_NETWORK_IDLE_TIMEOUT_MS,
            )

    def _dismiss_page_overlays(self, page: Any) -> None:
        """Click common consent/close controls and hide leftover dialogs."""
        for selector in _OVERLAY_DISMISS_SELECTORS:
            with suppress(Exception):
                locator = page.locator(selector)
                if locator.count() > 0 and locator.first.is_visible():
                    locator.first.click(timeout=1000)
        page.wait_for_timeout(500)
        hide_script = (
            "selectors => { for (const sel of selectors) {"
            " document.querySelectorAll(sel).forEach(el => {"
            " el.style.setProperty('display','none','important');"
            " el.style.setProperty('visibility','hidden','important');"
            " }); } }"
        )
        with suppress(Exception):
            evaluate_with_timeout(page, hide_script, list(_OVERLAY_HIDE_SELECTORS))

    def _open_closest_details(self, page: Any, selector: str) -> None:
        """Open the ``<details>`` ancestor of the first matching element."""
        with suppress(Exception):
            page.locator(selector).first.evaluate(
                "element => { const details = element.closest('details');"
                " if (details) details.open = true; }"
            )

    def _write_page_pdf(
        self,
        page: Any,
        pdf_path: Path,
        *,
        spa_ready: bool = False,
    ) -> Path | None:
        """Print the current page to ``pdf_path``."""
        Logger.info("Printing %s", pdf_path.name)
        if spa_ready:
            # ArcGIS Hub/item SPAs hide most content under print CSS.
            with suppress(Exception):
                page.emulate_media(media="screen")
            # Expanded Read more / Load more text sits in overflow shells and
            # sticky chrome; Chromium clips those at each page break otherwise.
            unclip_overflow_for_pdf(page)
        _stop_page_loading(page)
        if spa_ready:
            _print_pdf(
                page,
                pdf_path,
                format="Letter",
                printBackground=True,
                margin=_PDF_MARGINS,
            )
            return pdf_path if pdf_path.is_file() and pdf_path.stat().st_size > 0 else None
        _print_pdf(page, pdf_path, format="A4", printBackground=True)
        if pdf_path.is_file() and pdf_path.stat().st_size > 0:
            return pdf_path
        return None

    def _restart_browser(self) -> bool:
        """Close and relaunch Chromium (fresh session before each file download)."""
        self.close()
        return self._ensure_browser()

    def _ensure_browser(self) -> bool:
        """Start Chromium without a default page when not already running."""
        if self._session.browser:
            return True
        return self._session.start(create_page=False)
