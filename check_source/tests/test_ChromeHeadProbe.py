"""Tests for the browserless file probe used by source checks."""

import unittest
from unittest.mock import MagicMock, patch

from check_source.ChromeHeadProbe import ChromeHeadProbe
from collectors.ContentLengthProbe import ContentLengthProbe


class TestChromeHeadProbe(unittest.TestCase):
    """One session is opened lazily, reused, and closed."""

    @patch("check_source.ChromeHeadProbe.probe_download")
    @patch("check_source.ChromeHeadProbe.chrome_session")
    def test_reuses_one_session(self, make_session: MagicMock, probe: MagicMock) -> None:
        """Every probe in a run shares the session opened by the first."""
        probe.return_value = ContentLengthProbe(size_bytes=1)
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


if __name__ == "__main__":
    unittest.main()
