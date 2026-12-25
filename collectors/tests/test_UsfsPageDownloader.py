"""Tests for UsfsPageDownloader."""

import asyncio
import base64
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import ANY, MagicMock, patch

from collectors.ContentLengthProbe import ContentLengthProbe
from collectors.UsfsPageDownloader import UsfsPageDownloader, _PDF_PRINT_TIMEOUT_MS, _print_pdf
from utils.Logger import Logger


class TestUsfsPageDownloader(unittest.TestCase):
    def setUp(self) -> None:
        """Logger is required when a page is loaded or printed."""
        Logger.initialize(log_level="ERROR", log_file=False)

    @patch.object(UsfsPageDownloader, "_restart_browser", return_value=False)
    def test_download_file_returns_false_when_browser_unavailable(
        self, mock_restart: MagicMock
    ) -> None:
        downloader = UsfsPageDownloader()
        size, ok = downloader.download_file(
            "https://www.fs.usda.gov/rds/archive/products/RDS/x.zip",
            Path("x.zip"),
        )
        self.assertEqual(size, 0)
        self.assertFalse(ok)
        mock_restart.assert_called_once()

    @patch.object(UsfsPageDownloader, "close")
    @patch.object(UsfsPageDownloader, "_ensure_browser", return_value=True)
    def test_restart_browser_closes_before_relaunch(
        self, mock_ensure: MagicMock, mock_close: MagicMock
    ) -> None:
        downloader = UsfsPageDownloader()
        self.assertTrue(downloader._restart_browser())
        mock_close.assert_called_once()
        mock_ensure.assert_called_once()

    @patch.object(UsfsPageDownloader, "_ensure_browser", return_value=True)
    def test_fetch_content_length_returns_header_value(self, mock_ensure: MagicMock) -> None:
        """Non-ROSA P HEAD response Content-Length is parsed as an integer."""
        downloader = UsfsPageDownloader()
        mock_page = MagicMock()
        mock_response = MagicMock()
        mock_response.ok = True
        mock_response.headers = {"content-length": "4096"}
        mock_page.request.head.return_value = mock_response
        downloader._session.new_page = MagicMock(return_value=mock_page)

        size = downloader.fetch_content_length(
            "https://www.fs.usda.gov/rds/archive/products/RDS/x.zip"
        )

        self.assertEqual(size, 4096)
        mock_page.request.head.assert_called_once()
        mock_page.close.assert_called_once()

    def test_fetch_content_length_rosap_uses_chrome_probe(self) -> None:
        """ROSA P Content-Length uses Chrome-impersonated HEAD."""
        downloader = UsfsPageDownloader()
        with patch(
            "utils.ChromeRangeDownload.probe_download",
            return_value=ContentLengthProbe(size_bytes=2024010110),
        ) as mock_probe:
            size = downloader.fetch_content_length(
                "https://rosap.ntl.bts.gov/view/dot/7547/dot_7547_DS1.zip"
            )
        self.assertEqual(size, 2024010110)
        mock_probe.assert_called_once()

    @patch.object(UsfsPageDownloader, "_ensure_browser", return_value=False)
    def test_fetch_content_length_returns_none_without_browser(
        self, mock_ensure: MagicMock
    ) -> None:
        """Return None when Chromium is unavailable for non-ROSA P hosts."""
        downloader = UsfsPageDownloader()
        self.assertIsNone(
            downloader.fetch_content_length(
                "https://www.fs.usda.gov/rds/archive/products/RDS/x.zip"
            )
        )

    @patch.object(UsfsPageDownloader, "_ensure_browser", return_value=True)
    def test_probe_download_marks_404_as_access_error(
        self, mock_ensure: MagicMock
    ) -> None:
        """HTTP 404 must set access_error, not merely leave size unknown."""
        downloader = UsfsPageDownloader()
        mock_page = MagicMock()
        mock_response = MagicMock()
        mock_response.ok = False
        mock_response.status = 404
        mock_response.headers = {}
        mock_page.request.head.return_value = mock_response
        downloader._session.new_page = MagicMock(return_value=mock_page)

        probe = downloader.probe_download(
            "https://gaftp.epa.gov/missing.zip"
        )

        self.assertIsInstance(probe, ContentLengthProbe)
        self.assertIsNone(probe.size_bytes)
        self.assertEqual(probe.access_error, "HTTP 404")

    @patch.object(UsfsPageDownloader, "_ensure_browser", return_value=True)
    def test_probe_download_reports_content_type(
        self, mock_ensure: MagicMock
    ) -> None:
        """A successful probe returns Content-Type even without Content-Length."""
        downloader = UsfsPageDownloader()
        mock_page = MagicMock()
        mock_response = MagicMock()
        mock_response.ok = True
        mock_response.status = 200
        mock_response.headers = {"content-type": "text/html;charset=UTF-8"}
        mock_page.request.head.return_value = mock_response
        downloader._session.new_page = MagicMock(return_value=mock_page)

        probe = downloader.probe_download("https://enviro.epa.gov/enviro/em4ef.home")

        self.assertIsNone(probe.size_bytes)
        self.assertIsNone(probe.access_error)
        self.assertEqual(probe.content_type, "text/html;charset=UTF-8")
        self.assertIsNone(probe.last_modified)

    @patch.object(UsfsPageDownloader, "_ensure_browser", return_value=True)
    def test_probe_download_reports_last_modified_date(
        self, mock_ensure: MagicMock
    ) -> None:
        """Last-Modified is returned as a calendar date for source checks."""
        downloader = UsfsPageDownloader()
        mock_page = MagicMock()
        mock_response = MagicMock()
        mock_response.ok = True
        mock_response.status = 200
        mock_response.headers = {
            "content-length": "10",
            "last-modified": "Wed, 11 Nov 2026 08:00:00 GMT",
        }
        mock_page.request.head.return_value = mock_response
        downloader._session.new_page = MagicMock(return_value=mock_page)

        probe = downloader.probe_download("https://example.gov/data.csv")

        self.assertEqual(probe.size_bytes, 10)
        self.assertEqual(probe.last_modified, "2026-11-11")

    def test_probe_download_rosap_uses_chrome_probe(self) -> None:
        """ROSA P probe_download delegates to Chrome impersonation."""
        downloader = UsfsPageDownloader()
        expected = ContentLengthProbe(access_error="HTTP 403")
        with patch(
            "utils.ChromeRangeDownload.probe_download", return_value=expected
        ) as mock_probe:
            probe = downloader.probe_download(
                "https://rosap.ntl.bts.gov/view/dot/7547/dot_7547_DS1.zip"
            )
        self.assertEqual(probe, expected)
        mock_probe.assert_called_once()

    @patch.object(UsfsPageDownloader, "_restart_browser", return_value=True)
    def test_download_file_rosap_uses_chrome_ranges(
        self, mock_restart: MagicMock
    ) -> None:
        """ROSA P download_file skips Playwright and uses Chrome Ranges."""
        downloader = UsfsPageDownloader()
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "f.zip"
            with patch(
                "utils.ChromeRangeDownload.download_via_chrome_ranges",
                return_value=(9, True),
            ) as mock_chrome:
                size, ok = downloader.download_file(
                    "https://rosap.ntl.bts.gov/view/dot/1/f.zip",
                    dest,
                )
        self.assertTrue(ok)
        self.assertEqual(size, 9)
        mock_chrome.assert_called_once()
        mock_restart.assert_not_called()

    @patch("utils.download_with_progress.download_via_url")
    def test_download_file_xml_streams_via_requests(
        self, mock_stream: MagicMock
    ) -> None:
        """XML/CSV/JSON stream via requests instead of buffering in Playwright."""
        downloader = UsfsPageDownloader()

        def _write(url: str, dest: Path, **_kwargs: object) -> tuple[int, bool]:
            del url
            dest.write_bytes(b"<report/>")
            return 9, True

        mock_stream.side_effect = _write
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "report.xml"
            size, ok = downloader.download_file(
                "https://www.ssa.gov/appeals/DataSets/archive/05_FY2025/"
                "05_October_Average_Processing_Time_Report.xml",
                dest,
            )
            self.assertTrue(ok)
            self.assertEqual(size, 9)
            self.assertEqual(dest.read_bytes(), b"<report/>")
        mock_stream.assert_called_once()

    @patch("utils.download_with_progress.download_via_url")
    def test_download_file_json_streams_via_requests(
        self, mock_stream: MagicMock
    ) -> None:
        """JSON streams via requests, not expect_download."""
        downloader = UsfsPageDownloader()

        def _write(url: str, dest: Path, **_kwargs: object) -> tuple[int, bool]:
            del url
            dest.write_bytes(b'{"ok":true}')
            return 11, True

        mock_stream.side_effect = _write
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "data.json"
            size, ok = downloader.download_file(
                "https://www.ssa.gov/data/foo.json",
                dest,
            )
            self.assertTrue(ok)
            self.assertEqual(size, 11)
            self.assertEqual(dest.read_bytes(), b'{"ok":true}')
        mock_stream.assert_called_once()

    @patch.object(UsfsPageDownloader, "_restart_browser", return_value=True)
    def test_download_file_zip_uses_browser_download(
        self, mock_restart: MagicMock
    ) -> None:
        """ZIP files still use the Playwright download event."""
        downloader = UsfsPageDownloader()
        mock_page = MagicMock()
        mock_download = MagicMock()

        def _save_as(path: str) -> None:
            Path(path).write_bytes(b"PK\x03\x04")

        mock_download.save_as.side_effect = _save_as

        def _start_download(*_args: Any, **_kwargs: Any) -> None:
            handler = mock_page.on.call_args[0][1]
            handler(mock_download)
            raise Exception("Page.goto: Download is starting")

        mock_page.goto.side_effect = _start_download
        downloader._session.new_page = MagicMock(return_value=mock_page)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "names.zip"
            size, ok = downloader.download_file(
                "https://www.ssa.gov/oact/babynames/names.zip",
                dest,
            )
            self.assertTrue(ok)
            self.assertEqual(size, 4)
            self.assertEqual(dest.read_bytes(), b"PK\x03\x04")
        mock_page.on.assert_called_once()
        handler = mock_page.on.call_args[0][1]
        self.assertTrue(callable(handler))
        self.assertNotEqual(type(handler).__name__, "builtin_function_or_method")
        mock_page.wait_for_event.assert_not_called()
        mock_page.request.get.assert_not_called()
        mock_page.expect_download.assert_not_called()
        mock_restart.assert_called_once()

    @patch.object(UsfsPageDownloader, "_restart_browser", return_value=True)
    def test_download_file_waits_when_download_event_is_late(
        self, _mock_restart: MagicMock
    ) -> None:
        """A download that starts after goto still saves through wait_for_event."""
        downloader = UsfsPageDownloader()
        mock_page = MagicMock()
        mock_download = MagicMock()

        def _save_as(path: str) -> None:
            Path(path).write_bytes(b"PK\x03\x04")

        mock_download.save_as.side_effect = _save_as
        mock_page.goto.side_effect = Exception("Page.goto: Download is starting")
        mock_page.wait_for_event.return_value = mock_download
        downloader._session.new_page = MagicMock(return_value=mock_page)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "names.zip"
            size, ok = downloader.download_file(
                "https://www.ssa.gov/oact/babynames/names.zip",
                dest,
            )
            self.assertTrue(ok)
            self.assertEqual(size, 4)
        mock_page.wait_for_event.assert_called_once()

    @patch.object(UsfsPageDownloader, "_restart_browser", return_value=True)
    def test_download_file_returns_when_navigation_is_not_a_download(
        self, _mock_restart: MagicMock
    ) -> None:
        """A committed page response must not wait out the download timeout."""
        downloader = UsfsPageDownloader()
        mock_page = MagicMock()
        response = MagicMock()
        response.status = 403
        mock_page.goto.return_value = response
        downloader._session.new_page = MagicMock(return_value=mock_page)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "names.zip"
            size, ok = downloader.download_file(
                "https://www.fs.usda.gov/rds/archive/products/RDS/names.zip",
                dest,
            )
            self.assertEqual(size, 0)
            self.assertFalse(ok)
            self.assertFalse(dest.exists())
        mock_page.wait_for_event.assert_not_called()
        mock_page.expect_download.assert_not_called()

    @patch("collectors.UsfsPageDownloader.expand_read_more_and_load_more")
    @patch.object(UsfsPageDownloader, "_ensure_browser", return_value=True)
    def test_url_to_pdf_opens_details(
        self,
        _mock_ensure: MagicMock,
        mock_expand: MagicMock,
    ) -> None:
        """Complete Metadata (or any details ancestor) is opened before print."""
        downloader = UsfsPageDownloader()
        mock_page = MagicMock()
        downloader._session.new_page = MagicMock(return_value=mock_page)

        def _pdf(**kwargs: object) -> None:
            mock_page.context.new_cdp_session.return_value.send.assert_any_call(
                "Page.stopLoading"
            )
            Path(str(kwargs["path"])).write_bytes(b"%PDF")

        mock_page.pdf.side_effect = _pdf
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "c.pdf"
            ok = downloader.url_to_pdf(
                "https://catalog.data.gov/dataset/x",
                dest,
                open_details_selector="h2.complete-metadata-heading",
            )
        self.assertTrue(ok)
        mock_page.locator.assert_called_with("h2.complete-metadata-heading")
        mock_page.locator.return_value.first.evaluate.assert_called_once()
        mock_page.context.new_cdp_session.return_value.send.assert_any_call(
            "Page.stopLoading"
        )

    @patch.object(UsfsPageDownloader, "_ensure_browser", return_value=True)
    def test_url_html_to_pdf_keeps_stylesheets_and_images(self, _mock_ensure: MagicMock) -> None:
        """The document HTML is supplied, and CSS and image requests still load."""
        downloader = UsfsPageDownloader()
        mock_page = MagicMock()
        downloader._session.new_page = MagicMock(return_value=mock_page)

        def _pdf(**kwargs: object) -> None:
            Path(str(kwargs["path"])).write_bytes(b"%PDF")

        mock_page.pdf.side_effect = _pdf
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "landing.pdf"
            ok = downloader.url_html_to_pdf("https://www.ferc.gov/eqr", "<html></html>", dest)
        self.assertTrue(ok)
        handler = mock_page.route.call_args.args[1]
        document = MagicMock()
        document.request.resource_type = "document"
        document.request.url = "https://www.ferc.gov/eqr?check=1"
        handler(document)
        document.fulfill.assert_called_once()
        stylesheet = MagicMock()
        stylesheet.request.resource_type = "stylesheet"
        stylesheet.request.url = "https://www.ferc.gov/theme.css"
        handler(stylesheet)
        stylesheet.continue_.assert_called_once()
        stylesheet.fulfill.assert_not_called()

    @patch.object(UsfsPageDownloader, "_ensure_browser", return_value=True)
    def test_url_to_titled_pdf_uses_page_title(self, _mock_ensure: MagicMock) -> None:
        """HTML resource PDFs are named from the document title."""
        downloader = UsfsPageDownloader()
        mock_page = MagicMock()
        mock_page.title.return_value = "Background Information for Popular Names"
        downloader._session.new_page = MagicMock(return_value=mock_page)

        def _pdf(**kwargs: object) -> None:
            Path(str(kwargs["path"])).write_bytes(b"%PDF")

        mock_page.pdf.side_effect = _pdf
        with tempfile.TemporaryDirectory() as tmp:
            dest = downloader.url_to_titled_pdf(
                "https://www.ssa.gov/oact/babynames/limits.html",
                Path(tmp),
                fallback_stem="limits",
            )
        self.assertIsNotNone(dest)
        assert dest is not None
        self.assertEqual(dest.name, "Background_Information_for_Popular_Names.pdf")

    @patch.object(UsfsPageDownloader, "_ensure_browser", return_value=True)
    def test_url_to_titled_pdf_warns_when_render_fails(
        self, _mock_ensure: MagicMock
    ) -> None:
        """A failed print is a warning because callers can save the HTML instead."""
        Logger.initialize(log_level="WARNING")
        downloader = UsfsPageDownloader()
        downloader._session.new_page = MagicMock(return_value=MagicMock())
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            downloader,
            "_prepare_page_for_pdf",
            side_effect=Exception("Page.goto: Download is starting"),
        ), patch("collectors.UsfsPageDownloader.Logger") as mock_logger:
            dest = downloader.url_to_titled_pdf(
                "https://pasteur.epa.gov/uploads/10.23719/1531881/DATA_README.html",
                Path(tmp),
            )
        self.assertIsNone(dest)
        mock_logger.warning.assert_called_once()
        mock_logger.error.assert_not_called()

    @patch("collectors.UsfsPageDownloader.unclip_overflow_for_pdf")
    @patch("collectors.UsfsPageDownloader.expand_read_more_and_load_more")
    @patch.object(UsfsPageDownloader, "_ensure_browser", return_value=True)
    def test_url_to_titled_pdf_spa_ready_uses_screen_media(
        self,
        _mock_ensure: MagicMock,
        mock_expand: MagicMock,
        mock_unclip: MagicMock,
    ) -> None:
        """SPA pages emulate screen media and dismiss overlays before print."""
        downloader = UsfsPageDownloader()
        mock_page = MagicMock()
        mock_page.title.return_value = "ArcGIS Item"
        mock_page.locator.return_value.count.return_value = 0
        downloader._session.new_page = MagicMock(return_value=mock_page)

        def _pdf(**kwargs: object) -> None:
            Path(str(kwargs["path"])).write_bytes(b"%PDF")

        mock_page.pdf.side_effect = _pdf
        with tempfile.TemporaryDirectory() as tmp:
            dest = downloader.url_to_titled_pdf(
                "https://epa.maps.arcgis.com/home/item.html?id=abc",
                Path(tmp),
                fallback_stem="item",
                spa_ready=True,
            )
        self.assertIsNotNone(dest)
        mock_page.emulate_media.assert_called_with(media="screen")
        mock_page.wait_for_load_state.assert_any_call(
            "networkidle",
            timeout=ANY,
        )
        mock_expand.assert_called_once_with(mock_page)
        mock_unclip.assert_called_once_with(mock_page)

    def test_print_sends_a_timeout(self) -> None:
        """A real Playwright page gives Chromium's print call a deadline."""
        page = MagicMock()

        async def send(method: str, timeout_calculator: Any, params: dict[str, Any] | None = None) -> str:
            self.assertEqual(method, "pdf")
            self.assertEqual(timeout_calculator(None), _PDF_PRINT_TIMEOUT_MS)
            self.assertEqual(params["format"], "Letter")
            return base64.b64encode(b"%PDF").decode("ascii")

        page._impl_obj._channel.send = send
        page._sync = lambda coro: asyncio.run(coro)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "page.pdf"
            _print_pdf(page, dest, format="Letter", printBackground=True)
            self.assertEqual(dest.read_bytes(), b"%PDF")
        page.pdf.assert_not_called()


if __name__ == "__main__":
    unittest.main()
