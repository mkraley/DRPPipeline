"""Tests for DataGovLookback catalog-vs-project comparison."""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from utils.Logger import Logger
from verify.DataGovLookback import DataGovLookback
from verify.LookbackLinkProbe import LinkProbeOutcome

_DOCX = "https://www.epa.gov/data/notes.docx"


def _dataset(slug: str, *distributions: dict[str, str], public: bool = True) -> dict:
    """Build a GSA search result."""
    return {
        "slug": slug,
        "title": slug.title(),
        "dcat": {
            "accessLevel": "public" if public else "restricted public",
            "distribution": list(distributions),
        },
    }


def _client(*results: dict) -> MagicMock:
    """Build a catalog client returning two pages of results."""
    client = MagicMock()
    half = (len(results) + 1) // 2
    client.fetch_search_page.side_effect = [
        {"results": list(results[:half]), "after": "next"},
        {"results": list(results[half:])},
    ]
    return client


class TestDataGovLookback(unittest.TestCase):
    """Tests for DataGovLookback.run."""

    def setUp(self) -> None:
        """Quiet logging and create a project folder."""
        Logger.initialize(log_level="ERROR", log_file=False)
        self.folder = Path(__file__).parent / "_tmp_lookback"
        self.folder.mkdir(exist_ok=True)

    def tearDown(self) -> None:
        """Remove the project folder."""
        shutil.rmtree(self.folder, ignore_errors=True)

    def _projects(self) -> list[dict]:
        """Return one sourced project with a folder."""
        return [{
            "DRPID": 106,
            "source_url": "https://catalog.data.gov/dataset/sourced",
            "folder_path": str(self.folder),
            "datalumos_id": "250001",
            "published_url": "https://doi.org/x",
            "title": "Sourced",
        }]

    def test_reports_missed_file_with_probe(self) -> None:
        """A Word document skipped by the old rule is reported and probed."""
        client = _client(
            _dataset("sourced",
                     {"downloadURL": "https://www.epa.gov/data/a.xlsx", "format": "XLSX"},
                     {"downloadURL": _DOCX, "format": "DOCX"}),
            _dataset("other", public=False),
        )
        probe = MagicMock()
        probe.probe.return_value = LinkProbeOutcome("file", 200, "application/msword", 10)
        missed, unsourced, summary = DataGovLookback(
            client, self._projects(), probe=probe, page_delay=0
        ).run()
        self.assertEqual(len(missed), 1)
        row = missed[0]
        self.assertEqual((row["DRPID"], row["file_url"], row["filename"]),
                         (106, _DOCX, "notes.docx"))
        self.assertEqual((row["published"], row["in_folder"], row["verdict"]),
                         ("yes", "no", "file"))
        self.assertEqual(unsourced, [])
        self.assertEqual(summary["unsourced: not public"], 1)

    def test_in_folder_when_file_present(self) -> None:
        """A missed file already in the folder is marked present."""
        (self.folder / "notes.docx").write_bytes(b"x")
        client = _client(_dataset("sourced", {"downloadURL": _DOCX, "format": "DOCX"}))
        missed, _unsourced, _summary = DataGovLookback(
            client, self._projects(), page_delay=0
        ).run()
        self.assertEqual((missed[0]["in_folder"], missed[0]["verdict"]),
                         ("yes", "not probed"))

    def test_unsourced_reasons(self) -> None:
        """Unsourced datasets are split by which rule would accept them."""
        client = _client(
            _dataset("new-csv", {"downloadURL": "https://x.gov/a.csv", "format": "CSV"}),
            _dataset("only-docx", {"downloadURL": _DOCX, "format": "DOCX"}),
            _dataset("page-only", {"downloadURL": "https://x.gov/p.html"}),
        )
        _missed, unsourced, summary = DataGovLookback(
            client, self._projects(), page_delay=0
        ).run()
        reasons = {row["slug"]: row["reason"] for row in unsourced}
        self.assertEqual(reasons["only-docx"], "qualifies only under new rule")
        self.assertTrue(reasons["new-csv"].startswith("qualified under old rule"))
        self.assertEqual(summary["unsourced: no downloadable file"], 1)
        self.assertEqual(summary["sourced projects no longer in catalog"], 1)


if __name__ == "__main__":
    unittest.main()
