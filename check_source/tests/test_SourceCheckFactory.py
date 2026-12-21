"""Tests for choosing the source comparer."""

import unittest

from check_source.DataGovSourceCheck import DataGovSourceCheck
from check_source.SourceCheckFactory import SourceComparerNotImplemented, create_comparer
from check_source.UsfsSourceCheck import UsfsSourceCheck


class TestCreateComparer(unittest.TestCase):
    """Each implemented source gets its comparer; others raise."""

    def test_usfs(self) -> None:
        """USFS keeps its own comparer."""
        self.assertIsInstance(create_comparer("usfs"), UsfsSourceCheck)

    def test_epa_and_ssa_use_the_datagov_comparer(self) -> None:
        """Both Data.gov sources share one comparer."""
        self.assertIsInstance(create_comparer("EPA"), DataGovSourceCheck)
        self.assertIsInstance(create_comparer("ssa"), DataGovSourceCheck)

    def test_ssa_does_not_compare_keywords(self) -> None:
        """SSA's catalog-wide re-tagging is not treated as an update."""
        self.assertNotIn("keywords", create_comparer("ssa")._metadata_keys)
        self.assertIn("keywords", create_comparer("epa")._metadata_keys)

    def test_other_source_raises(self) -> None:
        """Sources without a comparer say so."""
        with self.assertRaises(SourceComparerNotImplemented):
            create_comparer("bts")


if __name__ == "__main__":
    unittest.main()
