"""Tests for LookbackLinkProbe link classification."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

import requests

from verify.LookbackLinkProbe import LookbackLinkProbe


def _response(status: int, headers: dict[str, str]) -> MagicMock:
    """Build a stub HTTP response."""
    response = MagicMock()
    response.status_code = status
    response.headers = headers
    return response


class TestLookbackLinkProbe(unittest.TestCase):
    """Tests for LookbackLinkProbe.probe."""

    def test_file_with_size(self) -> None:
        """A non-HTML 200 response is a file with its Content-Length."""
        session = MagicMock()
        session.head.return_value = _response(
            200, {"content-type": "application/msword", "content-length": "2048"}
        )
        outcome = LookbackLinkProbe(session).probe("https://x.gov/a.docx")
        self.assertEqual(outcome.verdict, "file")
        self.assertEqual(outcome.size_bytes, 2048)
        session.get.assert_not_called()

    def test_html_response_is_web_page(self) -> None:
        """An HTML response is classified as a web page."""
        session = MagicMock()
        session.head.return_value = _response(200, {"content-type": "text/html"})
        outcome = LookbackLinkProbe(session).probe("https://x.gov/app.home")
        self.assertEqual(outcome.verdict, "web page")

    def test_rejected_head_falls_back_to_get(self) -> None:
        """HTTP 405 on HEAD retries with a streamed GET."""
        session = MagicMock()
        session.head.return_value = _response(405, {})
        session.get.return_value = _response(200, {"content-type": "text/csv"})
        outcome = LookbackLinkProbe(session).probe("https://x.gov/data")
        self.assertEqual(outcome.verdict, "file")
        self.assertTrue(session.get.call_args.kwargs["stream"])

    def test_http_error(self) -> None:
        """A 4xx status after fallback is reported as an HTTP error."""
        session = MagicMock()
        session.head.return_value = _response(404, {"content-type": "text/html"})
        outcome = LookbackLinkProbe(session).probe("https://x.gov/gone.pdf")
        self.assertEqual((outcome.verdict, outcome.status), ("http error", 404))

    def test_unreachable_host_is_not_retried(self) -> None:
        """After a connection failure the same host is skipped."""
        session = MagicMock()
        session.head.side_effect = requests.ConnectTimeout("slow")
        probe = LookbackLinkProbe(session)
        self.assertEqual(probe.probe("https://slow.gov/a").verdict, "unreachable")
        self.assertEqual(probe.probe("https://slow.gov/b").verdict, "unreachable")
        self.assertEqual(session.head.call_count, 1)


if __name__ == "__main__":
    unittest.main()
