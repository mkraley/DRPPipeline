"""Tests for the browserless file probe used by source checks."""

import unittest
from unittest.mock import MagicMock, patch

import requests

from check_source.ChromeHeadProbe import ChromeHeadProbe, plain_head_content_type
from collectors.ContentLengthProbe import ContentLengthProbe


class TestChromeHeadProbe(unittest.TestCase):
    """One session is opened lazily, reused, and closed."""

    @patch("check_source.ChromeHeadProbe.probe_download")
    @patch("check_source.ChromeHeadProbe.chrome_session")
    def test_reuses_one_session(self, make_session: MagicMock, probe: MagicMock) -> None:
        """Every probe in a run shares the session opened by the first."""
        probe.return_value = ContentLengthProbe(size_bytes=1, content_type="text/csv")
        prober = ChromeHeadProbe()
        prober.probe_download("https://example.gov/a.csv")
        prober.probe_download("https://example.gov/b.csv")
        make_session.assert_called_once()
        self.assertIs(probe.call_args.kwargs["session"], make_session.return_value)
        prober.close()
        make_session.return_value.close.assert_called_once()

    def test_close_without_probes(self) -> None:
        """Closing before any probe does nothing."""
        ChromeHeadProbe().close()

    @patch("check_source.ChromeHeadProbe.probe_download", return_value=ContentLengthProbe())
    def test_missing_type_uses_the_plain_lookup(self, _probe: MagicMock) -> None:
        """A GitHub page with no impersonated Content-Type is still seen as HTML."""
        prober = ChromeHeadProbe(session=MagicMock(), content_type_lookup=lambda _url: "text/html")
        probe = prober.probe_download("https://github.com/USEPA/CMAQ")
        self.assertEqual(probe.content_type, "text/html")

    @patch(
        "check_source.ChromeHeadProbe.probe_download",
        return_value=ContentLengthProbe(access_error="HTTP 404"),
    )
    def test_access_error_skips_the_lookup(self, _probe: MagicMock) -> None:
        """An inaccessible file is not probed again."""
        lookup = MagicMock()
        ChromeHeadProbe(session=MagicMock(), content_type_lookup=lookup).probe_download("https://x.gov/a")
        lookup.assert_not_called()


class TestPlainHeadContentType(unittest.TestCase):
    """The plain HEAD fallback returns a type or None."""

    @patch("check_source.ChromeHeadProbe.requests.head")
    def test_returns_header(self, head: MagicMock) -> None:
        """A successful HEAD returns its Content-Type."""
        head.return_value = MagicMock(status_code=200, headers={"Content-Type": "text/html"})
        self.assertEqual(plain_head_content_type("https://github.com/x"), "text/html")

    @patch("check_source.ChromeHeadProbe.requests.head")
    def test_error_status_is_none(self, head: MagicMock) -> None:
        """An error response gives no type."""
        head.return_value = MagicMock(status_code=403, headers={"Content-Type": "text/html"})
        self.assertIsNone(plain_head_content_type("https://www.ssa.gov/x"))

    @patch("check_source.ChromeHeadProbe.requests.head", side_effect=requests.ConnectionError)
    def test_connection_failure_is_none(self, _head: MagicMock) -> None:
        """A failed request gives no type."""
        self.assertIsNone(plain_head_content_type("https://down.example/x"))


if __name__ == "__main__":
    unittest.main()
