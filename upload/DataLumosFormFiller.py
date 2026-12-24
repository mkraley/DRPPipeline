"""
DataLumos form field population.

Handles filling all form fields on the DataLumos project page
including text inputs, WYSIWYG editors, dropdowns, and autocomplete fields.
"""

import re
from typing import List, NoReturn, Optional, TYPE_CHECKING

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError

from utils.Logger import Logger
from utils.datalumos_data_types import normalize_datalumos_data_types
from utils.summary_html import prepare_summary_for_datalumos_upload
from utils.temporal_utils import align_upload_time_period
from utils.title_utils import (
    DATALUMOS_TITLE_MAX_LENGTH,
    normalize_inventory_title,
    prepare_datalumos_title,
    truncate_title_for_datalumos,
)

if TYPE_CHECKING:
    from upload.UploadIssueReporter import UploadIssueReporter

# Re-export for existing imports.
__all__ = [
    "DATALUMOS_TITLE_MAX_LENGTH",
    "DataLumosFormFiller",
    "prepare_datalumos_title",
    "truncate_title_for_datalumos",
]


def _is_empty(value: Optional[str]) -> bool:
    """Return True if value is None, empty, or whitespace-only."""
    return not value or value.strip() == ""


_NPS_AFFILIATION_ALIASES = frozenset(
    {
        "nps",
        "national park service",
        "u.s. national park service",
        "us national park service",
        "united states national park service",
    }
)
_NPS_AFFILIATION_FULL = (
    "United States Department of the Interior. National Park Service"
)


def normalize_person_affiliation(affiliation: str) -> str:
    """
    Expand short agency names to DataLumos organization labels for Person affiliation.

    ``National Park Service`` / ``NPS`` become the full Interior.NPS form used by
    DataLumos autocomplete.
    """
    cleaned = (affiliation or "").strip()
    if not cleaned:
        return ""
    if cleaned.casefold() in _NPS_AFFILIATION_ALIASES:
        return _NPS_AFFILIATION_FULL
    if cleaned.casefold() == _NPS_AFFILIATION_FULL.casefold():
        return _NPS_AFFILIATION_FULL
    return cleaned


def _debug_form_field(name: str, value: Optional[str] = None, *, n_chars: Optional[int] = None) -> None:
    """Log a single form field at DEBUG as it is filled (value may be long HTML)."""
    if n_chars is not None:
        Logger.debug(f"Upload form field {name}: {n_chars} character(s)")
        return
    if value is None:
        Logger.debug(f"Upload form field {name}: (none)")
        return
    preview = value.replace("\n", " ").strip()
    if len(preview) > 140:
        preview = preview[:140] + "…"
    Logger.debug(f"Upload form field {name}: {preview!r}")


class DataLumosFormFiller:
    """
    Fills form fields on the DataLumos project page.
    
    Handles different input types:
    - Text inputs
    - WYSIWYG editors (iframe-based)
    - Dropdown selections
    - Autocomplete/tag inputs (select2)
    """
    
    def __init__(
        self,
        page: Page,
        timeout: int = 2000,
        reporter: Optional["UploadIssueReporter"] = None,
    ) -> None:
        """
        Initialize the form filler.
        
        Args:
            page: Playwright Page object
            timeout: Default timeout in milliseconds
            reporter: When set, non-fatal warnings (e.g. title truncation) are
                persisted to the project record. Playwright action failures raise
                and are recorded as errors by the uploader.
        """
        self._page = page
        self._timeout = timeout
        self._reporter = reporter

    def _warn(self, msg: str) -> None:
        """Record a non-fatal warning (processing continues)."""
        if self._reporter is not None:
            self._reporter.warn(msg)
        else:
            Logger.warning(msg)

    def _fail(self, msg: str) -> NoReturn:
        """Abort form filling for this project; uploader records an error."""
        raise RuntimeError(msg)

    def wait_for_obscuring_elements(self) -> None:
        """
        Wait for any loading overlays or busy indicators to disappear.

        Looks for elements with id="busy" and waits for them to become hidden.

        Raises:
            RuntimeError: If the busy overlay does not clear in time.
        """
        busy_locator = self._page.locator("#busy")
        try:
            if busy_locator.count() > 0:
                busy_locator.first.wait_for(state="hidden", timeout=360000)  # 6 min
                self._page.wait_for_timeout(500)
        except PlaywrightTimeoutError as exc:
            self._fail(f"Timeout waiting for busy overlay to disappear: {exc}")

    def expand_all_sections(self) -> None:
        """
        Ensure metadata sections are expanded so form fields are interactable.

        Always ends on ``Collapse All`` (sections open). When already expanded,
        cycles collapse→expand so widgets such as Subject Terms select2 fully
        initialize — skipping that cycle left ``.select2-search__field`` in the
        DOM but not visible.

        Raises:
            RuntimeError: If the toggle never appears and the metadata form is
                not usable either.
        """
        toggle = self._page.locator("#expand-init")
        try:
            self.wait_for_obscuring_elements()
            toggle.wait_for(state="visible", timeout=30000)
        except PlaywrightTimeoutError as exc:
            if self._metadata_form_ready():
                Logger.debug(
                    "expand_all_sections: #expand-init not found; "
                    "metadata form already visible, continuing"
                )
                return
            self._fail(f"expand_all_sections: #expand-init not found: {exc}")

        try:
            if self._sections_already_expanded(toggle):
                self._click_expand_toggle(toggle)
            if not self._sections_already_expanded(toggle):
                self._click_expand_toggle(toggle)
            if not self._sections_already_expanded(toggle):
                self._click_expand_toggle(toggle, force=True)
        except PlaywrightTimeoutError as exc:
            if self._sections_already_expanded(toggle) or self._metadata_form_ready():
                Logger.debug(
                    "expand_all_sections: toggle click timed out but form looks "
                    f"ready; continuing ({exc})"
                )
                return
            self._fail(f"expand_all_sections: could not expand sections: {exc}")

        if not self._sections_already_expanded(toggle) and not self._metadata_form_ready():
            self._fail("expand_all_sections: sections still collapsed after toggle")

    def _sections_already_expanded(self, toggle) -> bool:
        """Return True when the toggle label indicates sections are open."""
        try:
            label = (toggle.inner_text(timeout=5000) or "").strip().casefold()
        except PlaywrightTimeoutError:
            return False
        return "collapse" in label

    def _click_expand_toggle(self, toggle, *, force: bool = False) -> None:
        """Click ``#expand-init`` once (collapse or expand depending on state)."""
        self.wait_for_obscuring_elements()
        toggle.scroll_into_view_if_needed()
        toggle.click(timeout=15000, force=force)
        self._page.wait_for_timeout(1500)

    def _metadata_form_ready(self) -> bool:
        """Return True when core metadata containers are visible without expand."""
        for selector in ("#groupAttr0", "#groupAttr1", "#edit-dcterms_description_0"):
            try:
                loc = self._page.locator(selector)
                if loc.count() == 0:
                    continue
                if loc.first.is_visible(timeout=2000):
                    return True
            except PlaywrightTimeoutError:
                continue
        return False
    
    def fill_title(self, title: str) -> None:
        """
        Fill the project title field and create the project.
        
        Args:
            title: Project title text
        """
        truncated = prepare_datalumos_title(title)
        if len(truncated) < len(" ".join(normalize_inventory_title(title).split())):
            self._warn(
                f"Title truncated from {len(' '.join(title.split()))} to "
                f"{len(truncated)} characters for DataLumos limit"
            )
        _debug_form_field("title", truncated)
        title_input = self._page.locator("#title")
        title_input.fill(truncated)

        save_apply_btn = self._page.get_by_role(
            "button", name=re.compile(r"Save\s*&\s*Apply", re.I)
        )
        self.wait_for_obscuring_elements()
        save_apply_btn.click()

        continue_btn = self._page.get_by_role("button", name="Continue To Project Workspace")
        self.wait_for_obscuring_elements()
        continue_btn.click()
        
        self.wait_for_obscuring_elements()
        self._page.wait_for_timeout(1000)

    def current_project_title(self) -> str:
        """
        Return the title currently shown in the project header editor.

        Returns:
            The title input value, stripped.
        """
        self._open_project_header_editor()
        title_input = self._page.locator("input#title[name='title']")
        title_input.wait_for(state="visible", timeout=self._timeout)
        return (title_input.input_value() or "").strip()

    def update_project_title(self, title: str) -> tuple[str, bool]:
        """
        Update the title on an existing DataLumos project workspace page.

        Clicks ``Edit Project Header``, fills ``#title``, and clicks
        ``Save & Apply`` (``.save-project``). Does not click Continue To
        Project Workspace (that button is for new projects).

        Args:
            title: Desired title from storage (colon rules applied here).

        Returns:
            ``(written_title, changed)`` where ``changed`` is False when the
            page already had the desired title.
        """
        desired = prepare_datalumos_title(title)
        self._open_project_header_editor()

        title_input = self._page.locator("input#title[name='title']")
        title_input.wait_for(state="visible", timeout=self._timeout)
        current = (title_input.input_value() or "").strip()
        if current == desired:
            Logger.info("DataLumos title already up to date (%s chars)", len(desired))
            return desired, False

        _debug_form_field("title", desired)
        title_input.fill(desired)

        save_apply_btn = self._page.locator("button.save-project")
        self.wait_for_obscuring_elements()
        save_apply_btn.click()
        self.wait_for_obscuring_elements()
        self._page.wait_for_timeout(1000)
        return desired, True

    def _open_project_header_editor(self) -> None:
        """Click Edit Project Header so the title input becomes visible."""
        title_input = self._page.locator("input#title[name='title']")
        if title_input.is_visible():
            return
        edit_header = self._page.locator("span", has_text="Edit Project Header").first
        self.wait_for_obscuring_elements()
        edit_header.wait_for(state="visible", timeout=self._timeout)
        edit_header.click()
        self.wait_for_obscuring_elements()
    
    def fill_agency(self, agencies: List[str]) -> None:
        """
        Fill the government agency field(s).
        
        Adds agency and office as separate values. Each non-empty value
        opens the add-value modal, selects Organization/Agency tab,
        fills orgName, and saves.
        
        Args:
            agencies: List of agency/office names to add (e.g. [agency, office])
        """
        for value in agencies:
            if _is_empty(value):
                continue
            value = value.strip()
            if value == 'CDC':
                value = 'United States Department of Health and Human Services. Centers for Disease Control and Prevention'
            _debug_form_field("agency_or_office", value)
            self._add_organization_agency(value)

    def fill_principal_investigators(self, people: List[dict]) -> None:
        """
        Add Principal Investigator people on the Person tab of add-value.

        Stays on the default Person tab. Fills first name, last name, and
        affiliation when present, then saves.

        Args:
            people: Dicts with ``first_name``, ``last_name``, ``affiliation``.
        """
        for person in people:
            if not isinstance(person, dict):
                continue
            first = str(person.get("first_name") or "").strip()
            last = str(person.get("last_name") or "").strip()
            affiliation = normalize_person_affiliation(
                str(person.get("affiliation") or "")
            )
            if not first and not last and not affiliation:
                continue
            _debug_form_field(
                "principal_investigator",
                f"{first} {last} ({affiliation})".strip(),
            )
            self._add_person_investigator(first, last, affiliation)

    def _open_agency_add_value_modal(self) -> None:
        """Click add value on Government Agency/Principal Investigator(s)."""
        add_value_selector = (
            "#groupAttr0 > div:nth-child(1) > div:nth-child(1) > div:nth-child(1) > "
            "a:nth-child(3) > span:nth-child(3)"
        )
        add_btn = self._page.locator(add_value_selector)
        self.wait_for_obscuring_elements()
        add_btn.click()

    def _add_organization_agency(self, value: str) -> None:
        """Add one Organization/Agency entry via the add-value modal."""
        self._open_agency_add_value_modal()
        agency_tab = self._page.locator('a[href="#org"]')
        self.wait_for_obscuring_elements()
        agency_tab.click()
        org_field = self._page.locator("#orgName")
        org_field.fill(value)
        self._page.wait_for_timeout(500)
        self._dismiss_autocomplete_dropdown()
        self.wait_for_obscuring_elements()
        self._page.locator(".save-org").click()

    def _add_person_investigator(
        self,
        first_name: str,
        last_name: str,
        affiliation: str,
    ) -> None:
        """Add one Person entry via the add-value modal (Person tab)."""
        self._open_agency_add_value_modal()
        # Modal defaults to Person; click the tab so we never stay on Organization.
        person_tab = self._page.locator('a[href="#person"]')
        self.wait_for_obscuring_elements()
        person_tab.click()
        if first_name:
            self._page.locator("#personFirstName").fill(first_name)
        if last_name:
            self._page.locator("#personLastName").fill(last_name)
        if affiliation:
            self._page.locator("#personOrgName").fill(affiliation)
            self._page.wait_for_timeout(500)
            self._dismiss_person_org_autocomplete()
        self._page.wait_for_timeout(300)
        self.wait_for_obscuring_elements()
        self._page.locator(".save-pi").click()

    def _dismiss_person_org_autocomplete(self) -> None:
        """Dismiss affiliation autocomplete so Save & Apply is clickable."""
        try:
            label = self._page.locator("label[for='personOrgName']")
            if label.is_visible(timeout=1000):
                label.click()
        except PlaywrightTimeoutError:
            try:
                header = self._page.locator(".modal-header, .modal-title").first
                if header.is_visible(timeout=1000):
                    header.click()
            except PlaywrightTimeoutError:
                self._page.keyboard.press("Escape")
        self._page.wait_for_timeout(300)
    
    def _dismiss_autocomplete_dropdown(self) -> None:
        """Dismiss any open autocomplete dropdown."""
        try:
            label = self._page.locator("label[for='orgName']")
            if label.is_visible(timeout=1000):
                label.click()
        except PlaywrightTimeoutError:
            try:
                label = self._page.locator(
                    "xpath=//label[contains(text(), 'Organization') or contains(text(), 'Agency')]"
                )
                if label.first.is_visible(timeout=1000):
                    label.first.click()
            except PlaywrightTimeoutError:
                try:
                    header = self._page.locator(".modal-header, .modal-title").first
                    if header.is_visible(timeout=1000):
                        header.click()
                except PlaywrightTimeoutError:
                    self._page.keyboard.press("Escape")
        
        self._page.wait_for_timeout(300)
    
    def fill_summary(self, summary: str) -> None:
        """Fill the summary/description field (WYSIWYG). Preserves HTML markup."""
        if _is_empty(summary):
            return
        html_summary = prepare_summary_for_datalumos_upload(summary)
        if _is_empty(html_summary):
            return
        _debug_form_field("summary (dcterms_description)", n_chars=len(html_summary))
        self._fill_wysiwyg(
            "#edit-dcterms_description_0",
            html_summary,
            "#groupAttr0 iframe.wysihtml5-sandbox",
            ".glyphicon-ok",
        )
    
    def fill_original_url(self, url: str) -> None:
        """Fill the original distribution URL field."""
        if _is_empty(url):
            return
        _debug_form_field("original_distribution_url (imeta_sourceURL)", url)
        self._fill_editable_inline(
            "#edit-imeta_sourceURL_0 > span:nth-child(1) > span:nth-child(2)",
            url,
        )
    
    def fill_keywords(self, keywords: List[str]) -> None:
        """
        Fill the Subject Terms field via select2 autocomplete.

        Opens the Subject Terms select2 (scoped under that label) so the search
        input is visible, then types each keyword and selects the matching option.

        Raises:
            RuntimeError: If a keyword cannot be added (Playwright timeout).
        """
        terms = [k.strip(" '") for k in keywords if len(k.strip(" '")) > 2]
        if not terms:
            return

        self._ensure_subject_terms_ready()
        for keyword in terms:
            try:
                self._add_subject_term(keyword)
            except PlaywrightTimeoutError as exc:
                self._fail(f"Could not add keyword '{keyword}': {exc}")

    def _ensure_subject_terms_ready(self) -> None:
        """Scroll Subject Terms into view and expand ``#groupAttr1`` if collapsed."""
        self.wait_for_obscuring_elements()
        panel = self._page.locator("#groupAttr1")
        try:
            panel.wait_for(state="attached", timeout=30000)
        except PlaywrightTimeoutError as exc:
            self._fail(f"Subject Terms panel #groupAttr1 not found: {exc}")

        classes = (panel.get_attribute("class") or "").split()
        collapsed = "collapse" in classes and "in" not in classes and "show" not in classes
        if collapsed:
            header = self._page.locator(
                'a[href="#groupAttr1"], [data-target="#groupAttr1"]'
            ).first
            self.wait_for_obscuring_elements()
            header.click(timeout=15000)
            self._page.wait_for_timeout(500)

        panel.scroll_into_view_if_needed()

    def _subject_terms_container(self):
        """Return the Subject Terms field container (label + select2)."""
        return self._page.locator("div").filter(
            has=self._page.locator("span").filter(
                has_text=re.compile(r"^Subject Terms$", re.I)
            )
        ).first

    def _add_subject_term(self, keyword: str) -> None:
        """Open Subject Terms select2, type ``keyword``, and choose the option."""
        self.wait_for_obscuring_elements()
        _debug_form_field("keyword (subject term)", keyword)
        container = self._subject_terms_container()
        container.wait_for(state="visible", timeout=30000)
        container.scroll_into_view_if_needed()

        selection = container.locator(
            ".select2-selection, .select2-selection--multiple, .select2-container"
        ).first
        try:
            selection.click(timeout=15000)
        except PlaywrightTimeoutError:
            selection.click(timeout=15000, force=True)

        search_field = self._visible_select2_search_field(container)
        search_field.wait_for(state="visible", timeout=15000)
        search_field.fill(keyword)
        self.wait_for_obscuring_elements()

        option = self._page.locator(
            f"xpath=//li[contains(@class, 'select2-results__option') and "
            f"normalize-space(text())='{keyword}']"
        ).first
        option.wait_for(state="visible", timeout=30000)
        option.click(timeout=15000)

    def _visible_select2_search_field(self, container):
        """
        Return the visible select2 search input for Subject Terms.

        Prefer an open dropdown field; fall back to a visible field inside the
        Subject Terms container (avoids hidden select2 inputs elsewhere on page).
        """
        open_field = self._page.locator(
            ".select2-container--open .select2-search__field"
        )
        if open_field.count() > 0:
            return open_field.first
        scoped = container.locator(".select2-search__field")
        if scoped.count() > 0:
            return scoped.first
        return self._page.locator(".select2-search__field:visible").first
    
    def _geographic_coverage_block(self):
        """Geographic coverage field container: label span, up two parent levels."""
        label = self._page.locator("span").filter(
            has_text=re.compile(r"Geographic coverage", re.I)
        ).first
        label.wait_for(state="visible", timeout=50000)
        return label.locator("xpath=./parent::*/parent::*")

    def _click_geographic_add_value(self) -> None:
        self.wait_for_obscuring_elements()
        block = self._geographic_coverage_block()
        block.scroll_into_view_if_needed()
        add_btn = block.get_by_title(re.compile(r"^add value$", re.I))
        add_btn.wait_for(state="visible", timeout=50000)
        add_btn.click()

    def _add_geographic_term(self, term: str) -> None:
        """Add one ICPSR geographic term via add-value, then modal or inline input."""
        self._click_geographic_add_value()

        geo_field = self._page.locator("#geoName")
        if geo_field.count() > 0:
            geo_field.first.wait_for(state="visible", timeout=50000)
            geo_field.first.fill(term)
            self._page.wait_for_timeout(500)
            save = self._page.locator(".save-geo")
            save.first.wait_for(state="visible", timeout=50000)
            save.first.click()
            self.wait_for_obscuring_elements()
            return

        url_input = self._page.locator(".editable-input > input:nth-child(1)").first
        url_input.wait_for(state="visible", timeout=50000)
        self.wait_for_obscuring_elements()
        url_input.fill(term)
        url_input.press("Enter")
        self.wait_for_obscuring_elements()

    def fill_geographic_coverage(self, coverage: str) -> None:
        """
        Fill the geographic coverage field with one or more ICPSR thesaurus terms.

        ``coverage`` is semicolon-delimited. Each term uses the section's
        ``add value`` link (title="add value") beside the Geographic coverage label.
        """
        from utils.IcpsrGeographicNormalizer import parse_geographic_coverage_field

        terms = parse_geographic_coverage_field(coverage)
        if not terms:
            return

        for term in terms:
            _debug_form_field("geographic_coverage (dcterms_location)", term)
            try:
                self._add_geographic_term(term)
            except PlaywrightTimeoutError as exc:
                self._fail(f"Could not add geographic term '{term}': {exc}")
    
    def fill_time_period(self, start: Optional[str], end: Optional[str]) -> None:
        """Fill the time period fields."""
        if _is_empty(start) and _is_empty(end):
            return

        formatted_start, formatted_end = align_upload_time_period(start, end)
        _debug_form_field(
            "time_period",
            f"start={formatted_start!r} end={formatted_end!r}",
        )

        add_btn = self._page.locator(
            "#groupAttr1 > div:nth-child(1) > div:nth-child(3) > div:nth-child(1) > "
            "a:nth-child(3) > span:nth-child(3)"
        )
        add_btn.wait_for(state="visible", timeout=50000)
        self.wait_for_obscuring_elements()
        add_btn.click()
        
        start_input = self._page.locator("#startDate")
        start_input.wait_for(state="visible", timeout=50000)
        self.wait_for_obscuring_elements()
        start_input.fill(formatted_start)
        
        end_input = self._page.locator("#endDate")
        end_input.wait_for(state="visible", timeout=50000)
        self.wait_for_obscuring_elements()
        end_input.fill(formatted_end)
        
        save_btn = self._page.locator(".save-dates")
        save_btn.wait_for(state="visible", timeout=50000)
        self.wait_for_obscuring_elements()
        save_btn.click()
        self.wait_for_obscuring_elements()

        # The time period modal (React-managed) intercepts pointer events on subsequent
        # fields if it stays open. Press Escape to dismiss it, then wait for the fade-out
        # animation to complete before returning.
        self._page.keyboard.press("Escape")
        try:
            self._page.locator(".modal.fade.in").wait_for(state="hidden", timeout=10000)
        except PlaywrightTimeoutError as exc:
            self._fail(
                f"Time period modal still visible after Escape: {exc}"
            )

    def fill_data_types(self, data_type: str) -> None:
        """
        Fill the data types field by selecting one or more checklist options.

        ``data_type`` may be a single label or several labels separated by semicolons.
        After clicking edit, an editable-checklist appears with label+span options.
        Clicks each label scoped to the kindOfData field, then saves within that block.
        """
        data_types = normalize_datalumos_data_types(data_type)
        if not data_types:
            if not _is_empty(data_type):
                self._fail(
                    f"Could not map data_types to DataLumos labels: {data_type!r}"
                )
            return

        _debug_form_field("data_types (kindOfData)", "; ".join(data_types))

        edit_btn = self._page.locator("#disco_kindOfData_0 > span:nth-child(2)")
        self.wait_for_obscuring_elements()
        edit_btn.click()
        self.wait_for_obscuring_elements()

        container = self._kind_of_data_edit_container()
        checklist = container.locator(".editable-checklist")
        checklist.wait_for(state="visible", timeout=50000)

        for label in data_types:
            self._select_data_type_option(checklist, label)

        save_btn = container.locator("button.editable-submit")
        save_btn.wait_for(state="visible", timeout=50000)
        self.wait_for_obscuring_elements()
        save_btn.click()
        self.wait_for_obscuring_elements()

    def _kind_of_data_edit_container(self):
        """Return the editable container for the open kindOfData checklist."""
        container = self._page.locator(
            ".editable-container:has(.editable-checklist)"
        ).last
        container.wait_for(state="visible", timeout=50000)
        return container

    def _select_data_type_option(self, checklist, label: str) -> None:
        """
        Select one kindOfData checklist option by its visible label text.

        DataLumos renders each option as ``label > span``; clicking the label
        toggles the checkbox. Falls back to ``check(force=True)`` when needed.
        """
        safe = label.replace("\\", "\\\\").replace('"', '\\"')
        option_label = checklist.locator(
            f'label:has(span:has-text("{safe}"))'
        ).first
        option_label.wait_for(state="visible", timeout=50000)
        self.wait_for_obscuring_elements()
        option_label.scroll_into_view_if_needed()
        option_label.click()

        checkbox = option_label.locator('input[type="checkbox"]')
        if checkbox.count() > 0:
            try:
                if not checkbox.is_checked():
                    checkbox.check(force=True)
            except PlaywrightTimeoutError as exc:
                self._fail(f"Could not verify data type checkbox for {label!r}: {exc}")
    
    def fill_collection_notes(
        self,
        notes: str,
        download_date: Optional[str] = None,
        updated_date: Optional[str] = None,
    ) -> None:
        """Fill the collection notes field, appending the download and update dates."""
        from utils.collection_note_text import collection_note_text

        combined = collection_note_text(
            notes or "",
            download_date or "",
            updated_date or "",
        )
        if not combined:
            return

        _debug_form_field("collection_notes (imeta_collectionNotes)", n_chars=len(combined))

        notes_html = prepare_summary_for_datalumos_upload(combined)
        self._fill_wysiwyg(
            "#edit-imeta_collectionNotes_0",
            notes_html,
            "#groupAttr1 iframe.wysihtml5-sandbox",
            ".editable-submit",
        )
    
    def _fill_editable_inline(
        self,
        edit_selector: str,
        value: str,
        *,
        fallback_selectors: List[str] | None = None,
    ) -> None:
        """
        Fill an inline-editable field (click edit, type in input, submit).

        Args:
            edit_selector: Selector for the edit button
            value: Value to fill
            fallback_selectors: Additional edit-button selectors to try
        """
        edit_btn = None
        for sel in [edit_selector, *(fallback_selectors or [])]:
            candidate = self._page.locator(sel).first
            try:
                candidate.wait_for(state="visible", timeout=5000)
                edit_btn = candidate
                break
            except PlaywrightTimeoutError:
                continue
        if edit_btn is None:
            raise PlaywrightTimeoutError(f"Edit control not found: {edit_selector}")

        self.wait_for_obscuring_elements()
        edit_btn.click()

        url_input = self._page.locator(".editable-input > input:nth-child(1)").first
        url_input.wait_for(state="visible", timeout=50000)
        self.wait_for_obscuring_elements()
        url_input.fill(value)
        url_input.press("Enter")
    
    def _fill_wysiwyg(
        self, edit_selector: str, text: str, frame_selector: str, save_selector: str
    ) -> None:
        """
        Fill a WYSIWYG editor field (iframe-based).

        Uses execCommand insertHTML and the wysihtml5 setValue API so HTML markup
        (paragraph breaks, links, bold, etc.) is rendered as rich text rather than
        literal tags.

        Args:
            edit_selector: Selector for the edit button
            text: HTML or plain text to set in the editor body
            frame_selector: Selector for the editor iframe
            save_selector: Selector for the save button
        """
        edit_btn = self._page.locator(edit_selector)
        self.wait_for_obscuring_elements()
        edit_btn.click()

        frame = self._page.frame_locator(frame_selector)
        body = frame.locator("body")
        body.wait_for(state="visible", timeout=50000)
        body.click()
        self._page.wait_for_timeout(300)

        self._insert_html_into_wysiwyg_body(body, text)

        self._page.wait_for_timeout(300)

        self.wait_for_obscuring_elements()
        save_btn = self._page.locator(save_selector).first
        self.wait_for_obscuring_elements()
        save_btn.click()

    def _set_wysiwyg_via_parent_editor(self, html: str) -> bool:
        """
        Set wysihtml5 content through the parent page editor API when available.

        Returns:
            True when a wysihtml5 ``setValue`` call succeeded.
        """
        return bool(
            self._page.evaluate(
                """(value) => {
                    for (const textarea of document.querySelectorAll("textarea")) {
                        const editor = textarea._wysihtml5 || textarea.wysihtml5;
                        if (editor && typeof editor.setValue === "function") {
                            editor.setValue(value, true);
                            return true;
                        }
                    }
                    return false;
                }""",
                html,
            )
        )

    def _insert_html_into_wysiwyg_body(self, body, html: str) -> None:
        """Insert HTML into the iframe editor using execCommand with innerHTML fallback."""
        body.evaluate(
            """(el, value) => {
                el.focus();
                const doc = el.ownerDocument;
                const selection = doc.getSelection();
                selection.removeAllRanges();
                const range = doc.createRange();
                range.selectNodeContents(el);
                selection.addRange(range);
                if (!doc.execCommand("insertHTML", false, value)) {
                    el.innerHTML = value;
                }
                el.dispatchEvent(new Event("input", { bubbles: true }));
                el.dispatchEvent(new Event("change", { bubbles: true }));
            }""",
            html,
        )
        self._set_wysiwyg_via_parent_editor(html)
