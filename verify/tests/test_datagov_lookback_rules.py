"""Tests for datagov_lookback_rules old-vs-new download rule comparison."""

from __future__ import annotations

import unittest

from verify.datagov_lookback_rules import (
    distribution_entries,
    missed_distributions,
    new_rule_accepts,
    old_rule_accepts,
)

_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _result(*distributions: dict[str, str]) -> dict[str, object]:
    """Build a GSA search result with the given distributions."""
    return {"slug": "s", "dcat": {"distribution": list(distributions)}}


class TestRules(unittest.TestCase):
    """Tests for the old and new rule predicates."""

    def test_old_rule_accepts_allowlisted_format_or_suffix(self) -> None:
        """CSV format or a .zip suffix passed the old allowlist."""
        self.assertTrue(old_rule_accepts("https://x.gov/a", "CSV"))
        self.assertTrue(old_rule_accepts("https://x.gov/a.zip", ""))

    def test_old_rule_rejected_word_documents(self) -> None:
        """A .docx link with a MIME-derived format failed the old allowlist."""
        self.assertFalse(old_rule_accepts("https://x.gov/a.docx", "DOCX"))
        self.assertTrue(new_rule_accepts("https://x.gov/a.docx", "DOCX"))

    def test_html_rejected_by_both_rules(self) -> None:
        """HTML pages are excluded by both rules."""
        self.assertFalse(old_rule_accepts("https://x.gov/a.html", ""))
        self.assertFalse(new_rule_accepts("https://x.gov/a", "HTML"))


class TestDistributionEntries(unittest.TestCase):
    """Tests for distribution_entries and missed_distributions."""

    def test_prefers_download_url_and_dedupes(self) -> None:
        """downloadURL wins over accessURL; repeated URLs are listed once."""
        result = _result(
            {"downloadURL": "https://x.gov/a.csv", "accessURL": "https://x.gov/p",
             "format": "CSV"},
            {"downloadURL": "https://x.gov/a.csv", "format": "CSV"},
            {"accessURL": "https://x.gov/api", "format": "API"},
        )
        entries = distribution_entries(result)
        self.assertEqual(
            [(entry.url, entry.url_kind) for entry in entries],
            [("https://x.gov/a.csv", "downloadURL"), ("https://x.gov/api", "accessURL")],
        )

    def test_media_type_used_when_format_missing(self) -> None:
        """A blank format falls back to the media type."""
        result = _result({"downloadURL": "https://x.gov/a.csv", "mediaType": "text/csv"})
        self.assertEqual(distribution_entries(result)[0].fmt, "CSV")

    def test_missed_lists_only_newly_accepted(self) -> None:
        """Only resources the old rule skipped and the new rule keeps are missed."""
        result = _result(
            {"downloadURL": "https://x.gov/a.xlsx", "format": "XLSX"},
            {"downloadURL": "https://x.gov/b.docx", "mediaType": _DOCX_MIME},
            {"downloadURL": "https://x.gov/c.html", "format": "HTML"},
        )
        self.assertEqual(
            [entry.url for entry in missed_distributions(result)],
            ["https://x.gov/b.docx"],
        )

    def test_missing_distribution_list(self) -> None:
        """Results without a distribution list yield nothing."""
        self.assertEqual(distribution_entries({"dcat": {"distribution": "x"}}), [])
        self.assertEqual(distribution_entries({}), [])


if __name__ == "__main__":
    unittest.main()
