"""Tests for reading comparable fields off a parsed Data.gov catalog page."""

import unittest

from check_source.DataGovCatalogRead import catalog_metadata, without_page_files


class TestCatalogMetadata(unittest.TestCase):
    """Only fields the collector stores unchanged are compared."""

    def test_keeps_comparable_fields(self) -> None:
        """Data types and geography are recomputed by the collector, so they are left out."""
        parsed = {
            "title": " Air ",
            "keywords": "air, ozone",
            "data_types": "Survey data",
            "geographic_coverage": "United States",
            "summary": "",
        }
        self.assertEqual(catalog_metadata(parsed), {"title": "Air", "keywords": "air, ozone"})

    def test_source_can_leave_out_a_field(self) -> None:
        """Only the requested fields are returned."""
        parsed = {"title": "Air", "keywords": "air, ozone"}
        self.assertEqual(catalog_metadata(parsed, ("title",)), {"title": "Air"})


class TestWithoutPageFiles(unittest.TestCase):
    """Printed pages are not deletions when the catalog still lists pages."""

    def test_no_page_files_keeps_everything(self) -> None:
        """Without printed pages, a published PDF missing from the catalog is a deletion."""
        published = {"report.pdf": 1}
        self.assertEqual(without_page_files(published, False, set()), published)

    def test_drops_unexplained_page_names(self) -> None:
        """PDF, HTML, and JSON names are dropped unless a data file has that name."""
        published = {"Home.pdf": 1, "notes.pdf": 2, "README.html": 3, "data.zip": 4}
        kept = without_page_files(published, True, {"notes.pdf"})
        self.assertEqual(kept, {"notes.pdf": 2, "data.zip": 4})


if __name__ == "__main__":
    unittest.main()
