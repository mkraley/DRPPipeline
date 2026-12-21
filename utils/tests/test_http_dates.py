"""Tests for HTTP date header parsing."""

import unittest

from utils.http_dates import last_modified_date


class TestLastModifiedDate(unittest.TestCase):
    """``last_modified_date`` returns a calendar date or None."""

    def test_http_date_becomes_iso_date(self) -> None:
        """An RFC 7231 date keeps only the calendar day."""
        self.assertEqual(last_modified_date("Wed, 11 Nov 2026 08:00:00 GMT"), "2026-11-11")

    def test_missing_header_is_none(self) -> None:
        """No header means no date."""
        self.assertIsNone(last_modified_date(None))
        self.assertIsNone(last_modified_date(""))

    def test_garbage_is_none(self) -> None:
        """An unparseable header is ignored rather than raising."""
        self.assertIsNone(last_modified_date("yesterday"))


if __name__ == "__main__":
    unittest.main()
