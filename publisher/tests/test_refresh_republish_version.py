"""Tests for refresh republish version labels."""

from __future__ import annotations

import unittest

from publisher.refresh_republish_version import (
    next_refresh_version,
    published_version_number,
    refresh_version_title,
)


class TestRefreshRepublishVersion(unittest.TestCase):
    """Version number and title for a source-refresh republish."""

    def test_v1_url_publishes_v2(self) -> None:
        """A V1 published URL becomes V2."""
        url = "https://www.datalumos.org/datalumos/project/257847/version/V1/view"
        self.assertEqual(published_version_number(url), 1)
        self.assertEqual(next_refresh_version(url), "V2")
        self.assertEqual(refresh_version_title(url, "2026-12-24"), "V2 2026-12-24")

    def test_v2_url_publishes_v3(self) -> None:
        """A later refresh publishes the next version."""
        url = "https://www.datalumos.org/datalumos/project/257847/version/V2/view"
        self.assertEqual(refresh_version_title(url, "2027-01-15"), "V3 2027-01-15")

    def test_missing_version_is_treated_as_v1(self) -> None:
        """A URL with no version segment publishes V2."""
        self.assertEqual(next_refresh_version("https://example.com/project"), "V2")

    def test_bad_collect_date_raises(self) -> None:
        """A missing or malformed collect date is rejected."""
        url = "https://www.datalumos.org/datalumos/project/1/version/V1/view"
        with self.assertRaises(ValueError):
            refresh_version_title(url, "")
        with self.assertRaises(ValueError):
            refresh_version_title(url, "12/24/2026")
