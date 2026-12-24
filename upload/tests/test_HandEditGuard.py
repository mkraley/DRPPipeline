"""Tests for keeping hand-edited DataLumos text during a refresh upload."""

from __future__ import annotations

import unittest
from dataclasses import replace
from unittest.mock import MagicMock, patch

from upload.DepositAttribute import flatten_attributes
from upload.DepositMetadata import DepositMetadata
from upload.DepositMetadataWriter import DepositMetadataWriter
from upload.HandEditGuard import hand_edited_fields, is_refresh_upload, refresh_baseline
from upload.deposit_field_match import match_fields
from upload.tests.deposit_attribute_samples import sample_payload
from utils.Logger import Logger

_PUBLISHED = DepositMetadata(
    title="Air",
    agencies=(),
    investigators=(),
    summary="<p>Daily readings.</p>",
    original_url="https://catalog.data.gov/dataset/air",
    keywords=("air", "ozone"),
    geography=(),
    time_start="",
    time_end="",
    data_types=(),
    notes="Collected (Downloaded 2026-01-02)",
)


def _payload(values: dict[str, str]) -> dict:
    """Return the sample payload with current values set by label."""
    payload = sample_payload()
    for wrapper in payload["allSections"][0]["groups"][0]["attributes"]:
        prop = wrapper["resourceProperty"]
        prop["value"] = values.get(prop["label"], prop["value"])
    return payload


def _stored(summary: str, keywords: str) -> dict[str, str]:
    """Current DataLumos values for the guarded fields."""
    return {
        "Summary": summary,
        "Subject Terms": keywords,
        "Alternative URL": _PUBLISHED.original_url,
        "Collection notes": _PUBLISHED.notes,
    }


class TestHandEditedFields(unittest.TestCase):
    """DataLumos values are compared with what was last published."""

    def _edited(self, summary: str, keywords: str) -> set[str]:
        matched = match_fields(flatten_attributes(_payload(_stored(summary, keywords))))
        return hand_edited_fields(matched, _PUBLISHED)

    def test_unchanged_values_are_not_edits(self) -> None:
        """Values identical to the last upload are free to overwrite."""
        self.assertEqual(self._edited(_PUBLISHED.summary, "air~~ozone"), set())

    def test_added_summary_text_is_an_edit(self) -> None:
        """Text appended on DataLumos marks the summary as hand-edited."""
        edited = self._edited(_PUBLISHED.summary + "<br>See project 3220.", "air~~ozone")
        self.assertEqual(edited, {"summary"})

    def test_keywords_compare_as_case_folded_set(self) -> None:
        """Order, case, and duplicates do not count; a missing term does."""
        self.assertEqual(self._edited(_PUBLISHED.summary, "Ozone~~air~~air"), set())
        self.assertEqual(self._edited(_PUBLISHED.summary, "air"), {"keywords"})


class TestRefreshBaseline(unittest.TestCase):
    """Only refresh rows get a baseline, restored from the source check."""

    def test_non_refresh_status_has_no_baseline(self) -> None:
        """A first upload has nothing on DataLumos to protect."""
        self.assertFalse(is_refresh_upload({"status": "collected"}))
        self.assertIsNone(refresh_baseline({"status": "collected"}))

    def test_refresh_baseline_restores_before_values(self) -> None:
        """Fields the check changed go back to their pre-change values."""
        project = {"DRPID": 5, "status": "collected - large - refresh", "summary": "New"}
        with patch("upload.HandEditGuard._metadata_before", return_value={"summary": "Old"}):
            baseline = refresh_baseline(project)
        self.assertEqual(baseline["summary"], "Old")
        self.assertEqual(project["summary"], "New")


class TestWriterKeepsHandEdits(unittest.TestCase):
    """The writer does not post a hand-edited field."""

    def setUp(self) -> None:
        """Logger is used by the writer."""
        Logger.initialize(log_level="ERROR", log_file=False)

    def test_hand_edited_summary_is_not_posted(self) -> None:
        """The summary keeps its DataLumos text; other changed fields are posted."""
        stored = _stored(_PUBLISHED.summary + "<br>Hand note", "air~~ozone")
        client = MagicMock()
        client.get_attributes.return_value = flatten_attributes(_payload(stored))
        client.suggest_subject_terms.return_value = []
        metadata = replace(_PUBLISHED, summary="<p>New text.</p>", notes="New notes")
        kept = DepositMetadataWriter(client).fill_metadata("/datalumos/9", metadata, _PUBLISHED)
        self.assertEqual(kept, {"summary"})
        posted = [call.args[2] for call in client.post_property.call_args_list]
        self.assertNotIn("<p>New text.</p>", posted)
        self.assertIn("New notes", posted)


if __name__ == "__main__":
    unittest.main()
