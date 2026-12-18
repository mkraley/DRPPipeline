"""Tests for datagov_lookback_report helpers."""

from __future__ import annotations

import shutil
import sqlite3
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts.datagov_lookback_report import (  # noqa: E402
    load_projects,
    source_settings,
    write_csv,
)


class TestSourceSettings(unittest.TestCase):
    """Tests for source_settings."""

    def test_reads_source_values_with_defaults(self) -> None:
        """Source key supplies db path and key; org slug defaults to the key."""
        config = {"sources": {"ssa": {"db_path": "ssa.db", "gsa_api_key": "k"}}}
        self.assertEqual(
            source_settings(config, "ssa"),
            {"db_path": "ssa.db", "api_key": "k", "org_slug": "ssa"},
        )

    def test_missing_source_or_key_raises(self) -> None:
        """Unknown sources and missing API keys are rejected."""
        with self.assertRaises(ValueError):
            source_settings({"sources": {}}, "epa")
        with self.assertRaises(ValueError):
            source_settings({"sources": {"epa": {}}}, "epa")


class TestFiles(unittest.TestCase):
    """Tests for load_projects and write_csv."""

    def setUp(self) -> None:
        """Create a scratch folder."""
        self.tmp = Path(__file__).parent / "_tmp_lookback_report"
        self.tmp.mkdir(exist_ok=True)

    def tearDown(self) -> None:
        """Remove the scratch folder."""
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_load_projects_uses_available_columns(self) -> None:
        """Columns missing from the table are left out of each row."""
        db_path = self.tmp / "t.db"
        con = sqlite3.connect(db_path)
        con.execute("create table projects (DRPID integer, source_url text, title text)")
        con.execute("insert into projects values (1, 'https://catalog.data.gov/dataset/a', 'A')")
        con.commit()
        con.close()
        rows = load_projects(db_path)
        self.assertEqual(
            rows,
            [{"DRPID": 1, "source_url": "https://catalog.data.gov/dataset/a", "title": "A"}],
        )

    def test_write_csv_uses_utf8_sig(self) -> None:
        """The report starts with a UTF-8 BOM and the header row."""
        path = self.tmp / "out.csv"
        write_csv(path, ["a", "b"], [{"a": 1, "b": "é", "extra": "x"}])
        raw = path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(raw.decode("utf-8-sig").splitlines(), ["a,b", "1,é"])


if __name__ == "__main__":
    unittest.main()
