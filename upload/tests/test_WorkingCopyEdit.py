"""Tests for deposit calls that edit an existing DataLumos project."""

import unittest
from unittest.mock import MagicMock

from upload.WorkingCopyEdit import WorkingCopyEdit


class TestWorkingCopyEdit(unittest.TestCase):
    """WorkingCopyEdit builds the calls found in deposit.min.js."""

    def setUp(self) -> None:
        """Use a client whose ``_call`` records the request."""
        self.client = MagicMock()
        self.edit = WorkingCopyEdit(self.client)

    def test_delete_file_uses_delete_path(self) -> None:
        """A file delete sends that file's resource path."""
        self.edit.delete_file("/datalumos/9/notes.csv")
        self.client.delete_path.assert_called_once_with("/datalumos/9/notes.csv")

    def test_delete_creator_is_a_get(self) -> None:
        """Removing a person is GET /deleteCreator."""
        self.edit.delete_creator("/datalumos/9", "icpsr_pi", "person", "Ab12")
        method, url = self.client._call.call_args.args[:2]
        self.assertEqual(method, "GET")
        self.assertIn("/deleteCreator?", url)
        self.assertIn("creatorType=person", url)
        self.assertIn("creatorId=Ab12", url)

    def test_delete_date_range_is_a_get(self) -> None:
        """Removing a time period is GET /deleteDateRange."""
        self.edit.delete_date_range("/datalumos/9", "dcterms_temporal", "timePeriod", "date")
        method, url = self.client._call.call_args.args[:2]
        self.assertEqual(method, "GET")
        self.assertIn("/deleteDateRange?", url)
        self.assertIn("mode=date", url)

    def test_edit_person_posts_the_replacement(self) -> None:
        """Editing an investigator is POST /editPerson with the new name."""
        self.edit.edit_person(
            "/datalumos/9",
            0,
            "icpsr_pi",
            "icpsr_pi",
            "Ada",
            "Lovelace",
            "Analytical Engines",
        )
        method, url = self.client._call.call_args.args[:2]
        self.assertEqual(method, "POST")
        self.assertIn("/editPerson?", url)
        self.assertIn("indexPos=0", url)
        self.assertIn("personFirstName=Ada", url)
        self.assertIn("personOrgName=Analytical", url)
        self.assertEqual(
            self.client._call.call_args.kwargs["content_type"],
            "application/json",
        )

    def test_edit_org_and_date_range(self) -> None:
        """Agency and time-period edits are POSTs with the new values."""
        self.edit.edit_org("/datalumos/9", 1, "org", "org", "Forest Service")
        self.edit.edit_date_range("/datalumos/9", 0, "2020-01-01", "2021-01-01", "timePeriod")
        first, second = self.client._call.call_args_list
        self.assertIn("/editOrg?", first.args[1])
        self.assertIn("orgName=Forest%20Service", first.args[1])
        self.assertIn("/editDateRange?", second.args[1])
        self.assertIn("startDate=2020-01-01", second.args[1])
