"""
Unit tests for DataLumosFormFiller.
"""

import re
import unittest
from unittest.mock import MagicMock, patch

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from utils.Args import Args
from utils.Logger import Logger
from utils.title_utils import (
    prepare_datalumos_title,
    truncate_title_for_datalumos,
)
from upload.DataLumosFormFiller import (
    DataLumosFormFiller,
    _is_empty,
    normalize_person_affiliation,
)


class TestDataLumosFormFiller(unittest.TestCase):
    """Test cases for DataLumosFormFiller."""

    @classmethod
    def setUpClass(cls) -> None:
        """Initialize Logger once for all tests."""
        Logger.initialize(log_level="WARNING")

    def setUp(self) -> None:
        """Set up test environment before each test."""
        self.mock_page = MagicMock()
        self.form_filler = DataLumosFormFiller(self.mock_page, timeout=5000)

    def test_init(self) -> None:
        """Test form filler initialization."""
        self.assertEqual(self.form_filler._page, self.mock_page)
        self.assertEqual(self.form_filler._timeout, 5000)

    def test_is_empty_helper(self) -> None:
        """Test _is_empty helper function."""
        self.assertTrue(_is_empty(None))
        self.assertTrue(_is_empty(""))
        self.assertTrue(_is_empty("   "))
        self.assertFalse(_is_empty("x"))
        self.assertFalse(_is_empty("  x  "))

    def test_truncate_title_for_datalumos_unchanged_when_short(self) -> None:
        title = "Short USFS dataset title"
        self.assertEqual(truncate_title_for_datalumos(title), title)

    def test_truncate_title_for_datalumos_normalizes_whitespace(self) -> None:
        title = "  Fuel   map   2020  "
        self.assertEqual(truncate_title_for_datalumos(title), "Fuel map 2020")

    def test_truncate_title_for_datalumos_breaks_at_word_boundary(self) -> None:
        words = ["word"] * 60
        title = " ".join(words)
        truncated = truncate_title_for_datalumos(title)
        self.assertLessEqual(len(truncated), 250)
        self.assertTrue(truncated.endswith("…"))
        self.assertNotIn("wordword", truncated)

    def test_truncate_title_for_datalumos_hard_cut_for_long_token(self) -> None:
        title = "x" * 300
        truncated = truncate_title_for_datalumos(title)
        self.assertEqual(len(truncated), 250)
        self.assertTrue(truncated.endswith("…"))

    def test_fill_title_truncates_long_title(self) -> None:
        """Test fill_title truncates titles over the DataLumos limit."""
        long_title = "dataset " * 80
        mock_title = MagicMock()
        mock_save_apply = MagicMock()
        mock_continue = MagicMock()

        def locator_side_effect(selector):
            if "#title" in selector:
                return mock_title
            return MagicMock()

        def get_by_role_side_effect(role, name=None):
            if role == "button" and isinstance(name, re.Pattern):
                return mock_save_apply
            if role == "button":
                return mock_continue
            return MagicMock()

        self.mock_page.locator.side_effect = locator_side_effect
        self.mock_page.get_by_role.side_effect = get_by_role_side_effect

        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            self.form_filler.fill_title(long_title)

        filled = mock_title.fill.call_args[0][0]
        self.assertLessEqual(len(filled), 250)
        self.assertNotEqual(filled, long_title)

    def test_wait_for_obscuring_elements_no_busy(self) -> None:
        """Test wait_for_obscuring_elements when no busy overlay present."""
        mock_busy = MagicMock()
        mock_busy.count.return_value = 0
        self.mock_page.locator.return_value = mock_busy
        
        self.form_filler.wait_for_obscuring_elements()
        
        mock_busy.count.assert_called_once()

    def test_wait_for_obscuring_elements_with_busy(self) -> None:
        """Test wait_for_obscuring_elements when busy overlay present."""
        mock_busy = MagicMock()
        mock_busy.count.return_value = 1
        mock_first = MagicMock()
        mock_busy.first = mock_first
        self.mock_page.locator.return_value = mock_busy
        
        self.form_filler.wait_for_obscuring_elements()
        
        mock_first.wait_for.assert_called_once_with(state="hidden", timeout=360000)
        self.mock_page.wait_for_timeout.assert_called_with(500)

    def test_wait_for_obscuring_elements_timeout_raises(self) -> None:
        """Busy overlay timeout aborts form filling."""
        mock_busy = MagicMock()
        mock_busy.count.return_value = 1
        mock_busy.first.wait_for.side_effect = PlaywrightTimeoutError("busy")
        self.mock_page.locator.return_value = mock_busy

        with self.assertRaises(RuntimeError) as ctx:
            self.form_filler.wait_for_obscuring_elements()
        self.assertIn("busy overlay", str(ctx.exception).lower())

    def test_fill_title(self) -> None:
        """Test fill_title fills title, Save & Apply, then Continue To Project Workspace."""
        mock_title = MagicMock()
        mock_save_apply = MagicMock()
        mock_continue = MagicMock()

        def locator_side_effect(selector):
            if "#title" in selector:
                return mock_title
            return MagicMock()

        def get_by_role_side_effect(role, name=None):
            if role == "button" and isinstance(name, re.Pattern):
                return mock_save_apply
            if role == "button":
                return mock_continue
            return MagicMock()

        self.mock_page.locator.side_effect = locator_side_effect
        self.mock_page.get_by_role.side_effect = get_by_role_side_effect

        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            self.form_filler.fill_title("Test Project")

        mock_title.fill.assert_called_once_with("Test Project")
        mock_save_apply.click.assert_called_once()
        mock_continue.click.assert_called_once()

    def test_prepare_datalumos_title_replaces_colons(self) -> None:
        """prepare_datalumos_title applies colon→em dash before DL truncation."""
        self.assertEqual(
            prepare_datalumos_title("Atlas Databases: 2003"),
            "Atlas Databases — 2003",
        )

    def test_update_project_title_skips_when_unchanged(self) -> None:
        """update_project_title does not click Save when the field matches."""
        mock_title = MagicMock()
        mock_title.input_value.return_value = "Atlas Databases — 2003"
        mock_title.is_visible.return_value = False
        mock_edit = MagicMock()

        def locator_side_effect(*args: object, **kwargs: object) -> MagicMock:
            selector = args[0] if args else ""
            if isinstance(selector, str) and "input#title" in selector:
                return mock_title
            if kwargs.get("has_text") == "Edit Project Header" or (
                len(args) >= 1 and args[0] == "span"
            ):
                mock_edit.first = mock_edit
                return mock_edit
            return MagicMock()

        self.mock_page.locator.side_effect = locator_side_effect
        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            written, changed = self.form_filler.update_project_title(
                "Atlas Databases: 2003"
            )

        self.assertEqual(written, "Atlas Databases — 2003")
        self.assertFalse(changed)
        mock_edit.click.assert_called_once()
        mock_title.fill.assert_not_called()

    def test_update_project_title_saves_when_changed(self) -> None:
        """update_project_title opens header editor, fills, and Save & Apply."""
        mock_title = MagicMock()
        mock_title.input_value.return_value = "Atlas Databases: 2003"
        mock_title.is_visible.return_value = False
        mock_edit = MagicMock()
        mock_save = MagicMock()

        def locator_side_effect(*args: object, **kwargs: object) -> MagicMock:
            selector = args[0] if args else ""
            if isinstance(selector, str) and "input#title" in selector:
                return mock_title
            if isinstance(selector, str) and "button.save-project" in selector:
                return mock_save
            if kwargs.get("has_text") == "Edit Project Header" or (
                len(args) >= 1 and args[0] == "span"
            ):
                mock_edit.first = mock_edit
                return mock_edit
            return MagicMock()

        self.mock_page.locator.side_effect = locator_side_effect
        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            written, changed = self.form_filler.update_project_title(
                "Atlas Databases: 2003"
            )

        self.assertEqual(written, "Atlas Databases — 2003")
        self.assertTrue(changed)
        mock_edit.click.assert_called_once()
        mock_title.fill.assert_called_once_with("Atlas Databases — 2003")
        mock_save.click.assert_called_once()

    def test_current_project_title_reads_the_header_field(self) -> None:
        """current_project_title opens the header editor and returns the value."""
        mock_title = MagicMock()
        mock_title.input_value.return_value = "  River gauges  "
        mock_title.is_visible.return_value = False
        mock_edit = MagicMock()

        def locator_side_effect(*args: object, **kwargs: object) -> MagicMock:
            selector = args[0] if args else ""
            if isinstance(selector, str) and "input#title" in selector:
                return mock_title
            if kwargs.get("has_text") == "Edit Project Header" or (
                len(args) >= 1 and args[0] == "span"
            ):
                mock_edit.first = mock_edit
                return mock_edit
            return MagicMock()

        self.mock_page.locator.side_effect = locator_side_effect
        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            title = self.form_filler.current_project_title()

        self.assertEqual(title, "River gauges")
        mock_edit.click.assert_called_once()

    def test_header_editor_stays_open_when_already_visible(self) -> None:
        """A second title call does not click Edit Project Header again."""
        mock_title = MagicMock()
        mock_title.input_value.return_value = "River gauges"
        mock_title.is_visible.return_value = True
        mock_edit = MagicMock()

        def locator_side_effect(*args: object, **kwargs: object) -> MagicMock:
            selector = args[0] if args else ""
            if isinstance(selector, str) and "input#title" in selector:
                return mock_title
            if kwargs.get("has_text") == "Edit Project Header" or (
                len(args) >= 1 and args[0] == "span"
            ):
                mock_edit.first = mock_edit
                return mock_edit
            return MagicMock()

        self.mock_page.locator.side_effect = locator_side_effect
        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            title = self.form_filler.current_project_title()

        self.assertEqual(title, "River gauges")
        mock_edit.click.assert_not_called()

    def test_fill_agency_skips_empty(self) -> None:
        """Test fill_agency skips empty values."""
        with unittest.mock.patch.object(self.form_filler, 'wait_for_obscuring_elements'):
            self.form_filler.fill_agency(["", "  ", "valid"])
        
        self.mock_page.locator.assert_called()

    def test_normalize_person_affiliation_expands_nps(self) -> None:
        """Short NPS labels expand to the DataLumos Interior.NPS form."""
        full = "United States Department of the Interior. National Park Service"
        self.assertEqual(normalize_person_affiliation("National Park Service"), full)
        self.assertEqual(normalize_person_affiliation("NPS"), full)
        self.assertEqual(normalize_person_affiliation("nps"), full)
        self.assertEqual(normalize_person_affiliation("Some University"), "Some University")
        self.assertEqual(normalize_person_affiliation(""), "")

    def test_fill_principal_investigators_uses_person_tab(self) -> None:
        """People stay on the Person tab and fill name/affiliation fields."""
        mock_add = MagicMock()
        mock_person_tab = MagicMock()
        mock_first = MagicMock()
        mock_last = MagicMock()
        mock_aff = MagicMock()
        mock_save = MagicMock()

        def locator_side_effect(selector: str) -> MagicMock:
            if "groupAttr0" in selector:
                return mock_add
            if 'href="#person"' in selector:
                return mock_person_tab
            if selector == "#personFirstName":
                return mock_first
            if selector == "#personLastName":
                return mock_last
            if selector == "#personOrgName":
                return mock_aff
            if selector == ".save-pi":
                return mock_save
            return MagicMock()

        self.mock_page.locator.side_effect = locator_side_effect
        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"), \
             unittest.mock.patch.object(self.form_filler, "_dismiss_person_org_autocomplete"):
            self.form_filler.fill_principal_investigators(
                [
                    {
                        "first_name": "Brian",
                        "last_name": "Witcher",
                        "affiliation": "National Park Service",
                    }
                ]
            )

        mock_add.click.assert_called_once()
        mock_person_tab.click.assert_called_once()
        mock_first.fill.assert_called_once_with("Brian")
        mock_last.fill.assert_called_once_with("Witcher")
        mock_aff.fill.assert_called_once_with(
            "United States Department of the Interior. National Park Service"
        )
        mock_save.click.assert_called_once()

    def test_fill_summary_skips_empty(self) -> None:
        """Test fill_summary returns early for empty input."""
        self.form_filler.fill_summary("")
        self.form_filler.fill_summary("   ")

        self.mock_page.locator.assert_not_called()

    def test_fill_summary_unescapes_html_before_wysiwyg(self) -> None:
        """Test fill_summary pastes unescaped HTML into the editor."""
        raw = "<p>Hello &lt;a href=&quot;https://example.com&quot;&gt;link&lt;/a&gt;</p>"
        with unittest.mock.patch.object(self.form_filler, "_fill_wysiwyg") as mock_fill:
            self.form_filler.fill_summary(raw)

        mock_fill.assert_called_once()
        html_arg = mock_fill.call_args[0][1]
        self.assertIn('<a href="https://example.com">link</a>', html_arg)
        self.assertNotIn("&lt;", html_arg)

    def test_fill_original_url_skips_empty(self) -> None:
        """Test fill_original_url returns early for empty input."""
        self.form_filler.fill_original_url("")
        self.form_filler.fill_original_url("   ")
        
        self.mock_page.locator.assert_not_called()

    def test_fill_keywords_skips_short(self) -> None:
        """Test fill_keywords skips keywords with 2 or fewer chars."""
        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"), \
             unittest.mock.patch.object(self.form_filler, "_ensure_subject_terms_ready") as mock_ready, \
             unittest.mock.patch.object(self.form_filler, "_add_subject_term") as mock_add:
            self.form_filler.fill_keywords(["ab", "a", "valid_keyword"])
        mock_ready.assert_called_once()
        mock_add.assert_called_once_with("valid_keyword")

    def test_fill_geographic_coverage_skips_empty(self) -> None:
        """Test fill_geographic_coverage returns early for empty input."""
        self.form_filler.fill_geographic_coverage("")

        self.mock_page.locator.assert_not_called()

    def test_expand_all_sections_raises_when_toggle_missing(self) -> None:
        """expand_all_sections aborts when toggle and form are both unavailable."""
        mock_toggle = MagicMock()
        mock_toggle.wait_for.side_effect = PlaywrightTimeoutError("missing")

        def locator_side_effect(selector: str) -> MagicMock:
            if selector == "#expand-init":
                return mock_toggle
            mock_other = MagicMock()
            mock_other.count.return_value = 0
            return mock_other

        self.mock_page.locator.side_effect = locator_side_effect

        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            with self.assertRaises(RuntimeError) as ctx:
                self.form_filler.expand_all_sections()
        self.assertIn("#expand-init", str(ctx.exception))

    def test_expand_all_sections_cycles_when_already_expanded(self) -> None:
        """Already-open sections still cycle collapse→expand to init select2."""
        mock_toggle = MagicMock()
        mock_toggle.inner_text.side_effect = [
            " Collapse All",
            " Expand All",
            " Collapse All",
            " Collapse All",
        ]

        self.mock_page.locator.return_value = mock_toggle

        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            self.form_filler.expand_all_sections()

        self.assertEqual(mock_toggle.click.call_count, 2)

    def test_expand_all_sections_clicks_when_collapsed(self) -> None:
        """When label is Expand All, click until sections show Collapse All."""
        mock_toggle = MagicMock()
        mock_toggle.inner_text.side_effect = [
            " Expand All",
            " Expand All",
            " Collapse All",
            " Collapse All",
        ]

        self.mock_page.locator.return_value = mock_toggle

        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            self.form_filler.expand_all_sections()

        mock_toggle.click.assert_called_once_with(timeout=15000, force=False)

    def test_expand_all_sections_continues_when_form_ready_without_toggle(self) -> None:
        """Missing toggle is non-fatal when metadata containers are already visible."""
        mock_toggle = MagicMock()
        mock_toggle.wait_for.side_effect = PlaywrightTimeoutError("missing")
        mock_form = MagicMock()
        mock_form.count.return_value = 1
        mock_form.first.is_visible.return_value = True

        def locator_side_effect(selector: str) -> MagicMock:
            if selector == "#expand-init":
                return mock_toggle
            return mock_form

        self.mock_page.locator.side_effect = locator_side_effect

        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            with patch("upload.DataLumosFormFiller.Logger.debug") as mock_debug:
                self.form_filler.expand_all_sections()
        mock_debug.assert_called_once()
        self.assertIn("metadata form already visible", mock_debug.call_args[0][0])

    def test_fill_data_types_unmapped_value_is_error(self) -> None:
        """An unmapped data type stops form filling."""
        with self.assertRaises(RuntimeError) as ctx:
            self.form_filler.fill_data_types("not-a-real-type")
        self.assertIn("Could not map data_types", str(ctx.exception))

    def test_geographic_coverage_block_uses_label_and_add_value(self) -> None:
        """Geographic add-value is found from the label span and title attribute."""
        mock_label = MagicMock()
        mock_block = MagicMock()
        mock_add = MagicMock()

        mock_label.locator.return_value = mock_block
        mock_block.get_by_title.return_value = mock_add

        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            self.mock_page.locator.return_value.filter.return_value.first = mock_label
            self.form_filler._click_geographic_add_value()

        mock_label.locator.assert_called_once_with("xpath=./parent::*/parent::*")
        mock_block.get_by_title.assert_called_once()
        mock_add.click.assert_called_once()

    def test_fill_geographic_coverage_uses_add_value_for_terms(self) -> None:
        """Test fill_geographic_coverage adds each term via add-value flow."""
        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"), \
             unittest.mock.patch.object(
                 self.form_filler, "_add_geographic_term"
             ) as mock_add:
            self.form_filler.fill_geographic_coverage("Oregon; United States")

        self.assertEqual(mock_add.call_count, 2)
        mock_add.assert_any_call("Oregon")
        mock_add.assert_any_call("United States")

    def test_fill_time_period_skips_empty(self) -> None:
        """Test fill_time_period returns early when both empty."""
        self.form_filler.fill_time_period(None, None)
        self.form_filler.fill_time_period("", "")
        
        self.mock_page.locator.assert_not_called()

    def test_fill_data_types_skips_empty(self) -> None:
        """Test fill_data_types returns early for empty input."""
        self.form_filler.fill_data_types("")
        
        self.mock_page.locator.assert_not_called()

    def test_fill_data_types_selects_multiple(self) -> None:
        """Test fill_data_types selects each semicolon-delimited checklist option."""
        mock_edit = MagicMock()
        mock_container = MagicMock()
        mock_checklist = MagicMock()
        mock_save = MagicMock()
        mock_option_one = MagicMock()
        mock_option_two = MagicMock()
        mock_checkbox = MagicMock()
        mock_checkbox.count.return_value = 0

        def checklist_locator_side_effect(selector: str) -> MagicMock:
            if "Observational data" in selector:
                return mock_option_one
            if "Geographic information system (GIS) data" in selector:
                return mock_option_two
            return MagicMock()

        mock_option_one.first = mock_option_one
        mock_option_two.first = mock_option_two
        mock_option_one.locator.return_value = mock_checkbox
        mock_option_two.locator.return_value = mock_checkbox
        mock_checklist.locator.side_effect = checklist_locator_side_effect
        mock_container.locator.side_effect = lambda selector: {
            ".editable-checklist": mock_checklist,
            "button.editable-submit": mock_save,
        }[selector]
        mock_container.last = mock_container

        def locator_side_effect(selector: str) -> MagicMock:
            if selector == "#disco_kindOfData_0 > span:nth-child(2)":
                return mock_edit
            if ".editable-container:has(.editable-checklist)" in selector:
                return mock_container
            return MagicMock()

        self.mock_page.locator.side_effect = locator_side_effect

        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            self.form_filler.fill_data_types(
                "Observational data; Geographic information system (GIS) data"
            )

        mock_edit.click.assert_called_once()
        mock_option_one.click.assert_called_once()
        mock_option_two.click.assert_called_once()
        mock_save.click.assert_called_once()

    def test_fill_data_types_normalizes_short_aliases(self) -> None:
        """Short collector aliases are normalized before checklist selection."""
        mock_edit = MagicMock()
        mock_container = MagicMock()
        mock_checklist = MagicMock()
        mock_save = MagicMock()
        mock_option = MagicMock()
        mock_checkbox = MagicMock()
        mock_checkbox.count.return_value = 0

        mock_option.first = mock_option
        mock_option.locator.return_value = mock_checkbox
        mock_checklist.locator.return_value = mock_option
        mock_container.locator.side_effect = lambda selector: {
            ".editable-checklist": mock_checklist,
            "button.editable-submit": mock_save,
        }[selector]
        mock_container.last = mock_container

        def locator_side_effect(selector: str) -> MagicMock:
            if selector == "#disco_kindOfData_0 > span:nth-child(2)":
                return mock_edit
            if ".editable-container:has(.editable-checklist)" in selector:
                return mock_container
            return MagicMock()

        self.mock_page.locator.side_effect = locator_side_effect

        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            self.form_filler.fill_data_types("GIS")

        mock_checklist.locator.assert_called()
        called_selector = mock_checklist.locator.call_args[0][0]
        self.assertIn("Geographic information system (GIS) data", called_selector)
        mock_option.click.assert_called_once()
        mock_save.click.assert_called_once()

    def test_fill_time_period_formats_january_first_as_year(self) -> None:
        """January 1 dates are entered as year-only values in DataLumos."""
        mock_add = MagicMock()
        mock_start = MagicMock()
        mock_end = MagicMock()
        mock_save = MagicMock()

        def locator_side_effect(selector: str) -> MagicMock:
            if selector == "#startDate":
                return mock_start
            if selector == "#endDate":
                return mock_end
            if selector == ".save-dates":
                return mock_save
            return mock_add

        self.mock_page.locator.side_effect = locator_side_effect

        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            with unittest.mock.patch.object(self.form_filler._page.keyboard, "press"):
                self.form_filler.fill_time_period("2004-01-01", "2026-01-01")

        mock_start.fill.assert_called_once_with("2004")
        mock_end.fill.assert_called_once_with("2026")

    def test_fill_time_period_truncates_full_start_when_end_is_year(self) -> None:
        """A yyyy-mm-dd start is entered as a year when the end date is a year."""
        mock_add = MagicMock()
        mock_start = MagicMock()
        mock_end = MagicMock()
        mock_save = MagicMock()

        def locator_side_effect(selector: str) -> MagicMock:
            if selector == "#startDate":
                return mock_start
            if selector == "#endDate":
                return mock_end
            if selector == ".save-dates":
                return mock_save
            return mock_add

        self.mock_page.locator.side_effect = locator_side_effect

        with unittest.mock.patch.object(self.form_filler, "wait_for_obscuring_elements"):
            with unittest.mock.patch.object(self.form_filler._page.keyboard, "press"):
                self.form_filler.fill_time_period("2014-06-15", "2020")

        mock_start.fill.assert_called_once_with("2014")
        mock_end.fill.assert_called_once_with("2020")

    def test_fill_collection_notes_skips_empty(self) -> None:
        """Test fill_collection_notes returns early when both empty."""
        self.form_filler.fill_collection_notes("", None)
        self.form_filler.fill_collection_notes("", "")
        
        self.mock_page.locator.assert_not_called()

    def test_fill_keywords_raises_on_playwright_timeout(self) -> None:
        """Keyword add failures abort the project instead of warning."""
        form_filler = DataLumosFormFiller(self.mock_page, timeout=5000)

        with unittest.mock.patch.object(form_filler, "wait_for_obscuring_elements"), \
             unittest.mock.patch.object(form_filler, "_ensure_subject_terms_ready"), \
             unittest.mock.patch.object(
                 form_filler,
                 "_add_subject_term",
                 side_effect=PlaywrightTimeoutError("timeout"),
             ):
            with self.assertRaises(RuntimeError) as ctx:
                form_filler.fill_keywords(["Oregon"])
        self.assertIn("Oregon", str(ctx.exception))

    def test_fill_keywords_opens_select2_before_typing(self) -> None:
        """Subject Terms select2 is opened so the search field becomes visible."""
        form_filler = DataLumosFormFiller(self.mock_page, timeout=5000)
        mock_container = MagicMock()
        mock_selection = MagicMock()
        mock_search = MagicMock()
        mock_option = MagicMock()
        mock_container.locator.return_value.first = mock_selection
        mock_option.first = mock_option

        with unittest.mock.patch.object(form_filler, "wait_for_obscuring_elements"), \
             unittest.mock.patch.object(form_filler, "_ensure_subject_terms_ready"), \
             unittest.mock.patch.object(
                 form_filler, "_subject_terms_container", return_value=mock_container
             ), \
             unittest.mock.patch.object(
                 form_filler, "_visible_select2_search_field", return_value=mock_search
             ):
            self.mock_page.locator.return_value = mock_option
            form_filler.fill_keywords(["Oregon"])

        mock_selection.click.assert_called()
        mock_search.fill.assert_called_once_with("Oregon")
        mock_option.click.assert_called_once_with(timeout=15000)

    def test_fill_geographic_coverage_raises_on_timeout(self) -> None:
        """Geographic term add failures abort the project."""
        with unittest.mock.patch.object(
            self.form_filler, "_add_geographic_term",
            side_effect=PlaywrightTimeoutError("geo"),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                self.form_filler.fill_geographic_coverage("Oregon")
        self.assertIn("Oregon", str(ctx.exception))


class TestDataLumosUploaderHelpers(unittest.TestCase):
    """Test DataLumosUploader helper methods."""

    @classmethod
    def setUpClass(cls) -> None:
        """Initialize Args and Logger for uploader tests."""
        import sys
        sys.argv = ["test", "upload"]
        Args._initialized = False
        Args.initialize()
        Logger.initialize(log_level="WARNING")

    def test_extract_workspace_id_found(self) -> None:
        """Test _extract_workspace_id extracts ID from URL."""
        from upload.DataLumosUploader import DataLumosUploader
        
        uploader = DataLumosUploader()
        url = "https://www.datalumos.org/datalumos/workspace?goToPath=/datalumos/239181"
        result = uploader._extract_workspace_id(url)
        self.assertEqual(result, "239181")

    def test_extract_workspace_id_not_found(self) -> None:
        """Test _extract_workspace_id returns None when no match."""
        from upload.DataLumosUploader import DataLumosUploader
        
        uploader = DataLumosUploader()
        result = uploader._extract_workspace_id("https://example.com/other")
        self.assertIsNone(result)

    def test_parse_keywords(self) -> None:
        """Test _parse_keywords parses comma-separated string."""
        from upload.DataLumosUploader import DataLumosUploader
        
        uploader = DataLumosUploader()
        result = uploader._parse_keywords("key1, key2, 'key3', [key4]")
        self.assertEqual(result, ["key1", "key2", "key3", "key4"])

    def test_parse_keywords_semicolon_or_comma(self) -> None:
        """Test _parse_keywords splits on semicolons or commas."""
        from upload.DataLumosUploader import DataLumosUploader

        uploader = DataLumosUploader()
        self.assertEqual(uploader._parse_keywords("a; b; c"), ["a", "b", "c"])
        self.assertEqual(uploader._parse_keywords("a, b; c"), ["a", "b", "c"])
        self.assertEqual(
            uploader._parse_keywords(
                "inlandWaters; Ecology, Ecosystems, & Environment; organic matter"
            ),
            [
                "inlandWaters",
                "Ecology",
                "Ecosystems",
                "Environment",
                "organic matter",
            ],
        )

    def test_parse_keywords_empty(self) -> None:
        """Test _parse_keywords returns empty list for empty input."""
        from upload.DataLumosUploader import DataLumosUploader
        
        uploader = DataLumosUploader()
        result = uploader._parse_keywords("")
        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()
