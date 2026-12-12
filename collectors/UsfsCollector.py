"""
USFS Research Data Archive collector for DRP Pipeline.

Harvests metadata and saves catalog pages (detail, metadata, file index) as PDF,
then downloads publication files listed under "Download all files below".
Files larger than 1 GB are not downloaded; catalog-listed sizes are still counted.
Catalog entries with only an external-archive data link are noted and skipped similarly.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from collectors.BudgetedDownload import BudgetedDownload
from collectors.CollectorBase import CollectorBase
from collectors.PlannedFile import PlannedFile
from utils.inventory_status import STATUS_COLLECTED
from collectors.UsfsMetadataExtractor import (
    AGENCY,
    OFFICE,
    infer_data_types,
    merge_usfs_metadata,
    fileindex_url_for_rds_id,
    metadata_url_for_rds_id,
    parse_data_access_links,
    parse_detail_page,
    parse_metadata_page,
    rds_id_from_source_url,
)
from collectors.UsfsPageDownloader import UsfsPageDownloader
from storage import Storage
from utils.Args import Args
from utils.Errors import abort_project, record_error, record_warning
from utils.Logger import Logger
from utils.download_with_progress import download_via_url
from utils.file_utils import create_output_folder, format_file_size, sanitize_filename
from utils.IcpsrGeographicNormalizer import (
    log_geographic_normalization,
    normalize_geographic_metadata,
)
from collectors.UsfsPageFetch import fetch_usfs_page_body

PublicationFile = Tuple[str, str, Optional[int]]

_HTML_EXTENSIONS = {".html", ".htm"}
_KEEP_EXTENSIONS = {".zip", ".csv", ".xlsx", ".xls"}
TOTAL_SIZE_WARN_BYTES = 50 * 1024**3  # 50 GB
_DOWNLOAD_TIMEOUT_SEC = 3600  # 1 hour read timeout for large-but-allowed files
_PDF_NAMES = ("catalog_detail.pdf", "metadata.pdf", "file_index.pdf")
STATUS_UPLOADED_LARGE_FILE = "uploaded - large file"
# FGDC parse fields kept in memory only; Storage has geographic_coverage instead.
_METADATA_KEYS_NOT_IN_STORAGE = frozenset({
    "geographic_extent_description",
    "place_keywords",
    "bounding_box",
})
_USFS_HOST = "fs.usda.gov"


def _fetch_usfs_page_body(
    url: str,
    page_downloader: UsfsPageDownloader,
    *,
    timeout: int = 60,
) -> Tuple[int, str, Optional[str], bool]:
    """Fetch USFS catalog HTML, using the browser when HTTP fails."""
    return fetch_usfs_page_body(url, page_downloader, timeout=timeout)


class UsfsCollector(CollectorBase):
    """Collect USFS RDS catalog metadata and publication files."""

    _storage_status_mode = "inventory"
    _storage_skip_keys = _METADATA_KEYS_NOT_IN_STORAGE
    _supports_refresh_download = True

    def __init__(self, headless: bool = True) -> None:
        """
        Initialize the collector.

        Args:
            headless: Launch Playwright headless when True.
        """
        self._headless = headless
        self._page_downloader: UsfsPageDownloader | None = None

    def run(self, drpid: int) -> None:
        """
        Run the collector for a single project (ModuleProtocol interface).

        Args:
            drpid: The DRPID of the project to process.
        """
        record, source_url = self.load_project(drpid)
        if record is None or source_url is None:
            return

        self._page_downloader = UsfsPageDownloader(headless=self._headless)
        try:
            self.finish_collect(source_url, drpid, record)
        except Exception as exc:
            record_error(drpid, f"Exception during USFS collection for DRPID {drpid}: {exc}")
        finally:
            self._page_downloader.close()
            self._page_downloader = None

    def _collect(
        self,
        url: str,
        drpid: int,
        record: dict[str, Any],
    ) -> dict[str, Any]:
        page_downloader = self._page_downloader
        if page_downloader is None:
            record_error(drpid, "USFS page downloader not initialized")
            return {}

        if not self.validate_url(drpid, url):
            return {}

        if "fs.usda.gov/rds/archive/catalog/" not in url:
            record_error(drpid, f"Not a USFS RDS catalog URL: {url}")
            return {}

        status, body, _content_type, _logical_404 = _fetch_usfs_page_body(url, page_downloader)
        if status != 200 or not body:
            record_error(drpid, f"Failed to fetch USFS detail page (status={status}): {url}")
            return {}

        detail = parse_detail_page(body, url)
        if not detail.get("title"):
            abort_project(drpid, "Title not found on USFS detail page")

        rds_id = rds_id_from_source_url(url)
        metadata: Dict[str, Any] = {}
        meta_body = ""
        if rds_id:
            meta_url = metadata_url_for_rds_id(rds_id)
            meta_status, meta_body, _, _ = _fetch_usfs_page_body(meta_url, page_downloader)
            if meta_status == 200 and meta_body:
                metadata = parse_metadata_page(meta_body)
            else:
                abort_project(
                    drpid,
                    f"Failed to fetch USFS metadata page (status={meta_status}): {meta_url}",
                )
        else:
            abort_project(drpid, f"Could not extract RDS id from URL: {url}")

        # Geographic coverage uses FGDC metadata HTML (above), before publication downloads.
        result = merge_usfs_metadata(detail, metadata)
        data_types = infer_data_types(
            result.get("title", ""),
            result.get("summary", ""),
            meta_body,
        )
        if data_types:
            result["data_types"] = data_types
        self._apply_geographic_coverage(drpid, result, metadata)
        result["agency"] = AGENCY
        result["office"] = OFFICE

        metadata_only = bool(Args.usfs_metadata_only)
        if metadata_only:
            Logger.info(
                "USFS metadata-only mode for DRPID %s (publication downloads skipped)",
                drpid,
            )

        folder_path = self._resolve_collection_folder(drpid, metadata_only)
        if not folder_path:
            record_error(drpid, "Failed to create output folder")
            return result

        links = parse_data_access_links(body, url)
        self._save_page_pdfs(drpid, page_downloader, folder_path, url, links)

        external_archive_url = links.get("external_archive_url", "")
        publication_files = links.get("publication_files", [])
        external_archive_only = bool(
            external_archive_url and not publication_files
        )

        if external_archive_only:
            record_warning(
                drpid,
                f"Data available via external archive (not downloaded): {external_archive_url}",
            )

        status_notes, inventory_bytes, inventory_exts, skipped_large = self._process_publication_files(
            drpid,
            page_downloader,
            folder_path,
            publication_files,
            download=not metadata_only,
        )

        if external_archive_only:
            status_notes.append(
                f"External archive (not downloaded): {external_archive_url}"
            )

        pdf_bytes = self._pdf_folder_bytes(folder_path)
        total_bytes = inventory_bytes + pdf_bytes
        all_exts = sorted(inventory_exts | {"pdf"})
        num_files = len(publication_files) + len(_PDF_NAMES)

        notes_parts = list(status_notes)
        if total_bytes > TOTAL_SIZE_WARN_BYTES:
            notes_parts.insert(
                0,
                f"TOTAL SIZE EXCEEDS 50 GB: {format_file_size(total_bytes)} "
                f"({num_files} files including items not downloaded; manual download may be required).",
            )

        result.update(
            {
                "folder_path": str(folder_path),
                "extensions": ", ".join(all_exts),
                "file_size": format_file_size(total_bytes),
                "num_files": num_files,
                "download_date": date.today().isoformat(),
            }
        )
        if notes_parts:
            result["status_notes"] = "\n".join(notes_parts)

        result["_skipped_large_file"] = skipped_large
        result["_external_archive"] = external_archive_only
        if not metadata_only:
            status = BudgetedDownload().commit_inventory(
                drpid,
                folder_path,
                _planned_publication_files(publication_files),
            )
            if status != STATUS_COLLECTED:
                result["status"] = status
            result["_skipped_large_file"] = status != STATUS_COLLECTED
            skipped_large = status != STATUS_COLLECTED
        Logger.info(
            "USFS collection complete for DRPID %s: %s files, %s",
            drpid,
            num_files,
            result.get("file_size"),
        )
        return result

    def _resolve_collection_folder(
        self,
        drpid: int,
        metadata_only: bool,
    ) -> Optional[Path]:
        """Return the output folder path, preserving existing contents in metadata-only mode."""
        if metadata_only:
            record = Storage.get(drpid) or {}
            stored = record.get("folder_path")
            if stored:
                path = Path(stored)
                if path.is_dir():
                    Logger.info("Using existing output folder (metadata-only): %s", path)
                    return path
            return create_output_folder(
                Path(Args.base_output_dir),
                drpid,
                recreate=False,
            )
        return create_output_folder(Path(Args.base_output_dir), drpid)

    def reprint_refresh_pages(self, drpid: int, folder: Path, url: str) -> None:
        """Print the catalog, metadata, and file-index pages."""
        page_downloader = self._page_downloader
        if page_downloader is None:
            record_error(drpid, "USFS page downloader not initialized")
            return
        rds_id = rds_id_from_source_url(url)
        links = {
            "metadata_url": metadata_url_for_rds_id(rds_id) if rds_id else "",
            "fileindex_url": fileindex_url_for_rds_id(rds_id) if rds_id else "",
        }
        self._save_page_pdfs(drpid, page_downloader, folder, url, links)

    def download_refresh_files(
        self,
        drpid: int,
        folder: Path,
        files: list[PlannedFile],
    ) -> tuple[list[str], bool]:
        """Download the refresh subset with the usual USFS file downloader."""
        notes, _total, _exts, skipped = self._process_publication_files(
            drpid,
            self._page_downloader,
            folder,
            [(item.relative_path, item.source_url, item.size_bytes) for item in files],
        )
        return list(notes), bool(skipped)

    def _apply_geographic_coverage(
        self,
        drpid: int,
        result: Dict[str, Any],
        metadata: Dict[str, Any],
    ) -> None:
        """Map FGDC geographic fields to ICPSR thesaurus terms on ``result``."""
        geo = normalize_geographic_metadata(
            geographic_extent_description=metadata.get("geographic_extent_description", ""),
            place_keywords=metadata.get("place_keywords"),
            bounding_box=metadata.get("bounding_box"),
        )
        log_geographic_normalization(
            geo,
            geographic_extent_description=metadata.get("geographic_extent_description", ""),
            place_keywords=metadata.get("place_keywords"),
            bounding_box=metadata.get("bounding_box"),
            context=f"DRPID {drpid}",
        )
        if geo.geographic_coverage:
            result["geographic_coverage"] = geo.geographic_coverage
        for warning in geo.warnings:
            record_warning(drpid, warning)

    def _save_page_pdfs(
        self,
        drpid: int,
        page_downloader: UsfsPageDownloader,
        folder_path: Path,
        catalog_url: str,
        links: dict[str, Any],
    ) -> None:
        pages = [
            ("catalog_detail.pdf", catalog_url),
            ("metadata.pdf", links.get("metadata_url", "")),
            ("file_index.pdf", links.get("fileindex_url", "")),
        ]
        for pdf_name, page_url in pages:
            if not page_url:
                abort_project(drpid, f"Missing URL for {pdf_name}")
            dest = folder_path / pdf_name
            if not page_downloader.url_to_pdf(page_url, dest):
                abort_project(drpid, f"Failed to save PDF: {pdf_name}")

    def _process_publication_files(
        self,
        drpid: int,
        page_downloader: UsfsPageDownloader | None,
        folder_path: Path,
        publication_files: List[PublicationFile],
        *,
        download: bool = True,
    ) -> Tuple[List[str], int, set[str], bool]:
        """
        Inventory publication files using catalog sizes; optionally download.

        Returns:
            (status_note_lines, total_bytes_for_inventory, extensions_set, skipped_large)
        """
        planned = _planned_publication_files(publication_files)
        exts = {
            suffix.lstrip(".").lower()
            for item in planned
            if (suffix := Path(item.filename()).suffix)
        }
        if not download:
            notes = _deferred_notes_without_download(folder_path, planned)
            return notes, _bytes_after_attempt(folder_path, planned, set()), exts, bool(notes)

        notes: List[str] = []
        failed: set[str] = set()

        def download_one(item: PlannedFile, dest: Path) -> bool:
            ok = self._download_publication_file(
                drpid, page_downloader, item, dest, notes, exts
            )
            if not ok:
                failed.add(item.relative_path)
            return ok

        outcome = BudgetedDownload().download_until_budget(
            drpid, folder_path, planned, download_one
        )
        notes.extend(outcome.notes)
        return notes, _bytes_after_attempt(folder_path, planned, failed), exts, outcome.deferred

    def _download_publication_file(
        self,
        drpid: int,
        page_downloader: UsfsPageDownloader | None,
        item: PlannedFile,
        dest: Path,
        notes: List[str],
        exts: set[str],
    ) -> bool:
        """Download one USFS file and convert HTML downloads to PDF."""
        if item.size_bytes is not None:
            Logger.info(
                "Downloading publication file: %s (%s)",
                item.filename(),
                format_file_size(item.size_bytes),
            )
        else:
            Logger.info("Downloading publication file: %s", item.filename())
        success = False
        if page_downloader is not None and _USFS_HOST in item.source_url:
            _written, success = page_downloader.download_file(item.source_url, dest)
        if not success:
            Logger.info("HTTP download starting: %s", item.filename())
            _written, success = download_via_url(
                item.source_url, dest, timeout_sec=_DOWNLOAD_TIMEOUT_SEC
            )
        if not success:
            record_error(drpid, f"Download failed: {item.filename()} - {item.source_url}")
            notes.append(f"Download failed: {item.filename()} - {item.source_url}")
            return False
        if dest.is_file():
            Logger.info("Downloaded publication file: %s", item.filename())
            self._convert_html_download(drpid, page_downloader, dest, exts)
        return True

    def _convert_html_download(
        self,
        drpid: int,
        page_downloader: UsfsPageDownloader | None,
        dest: Path,
        exts: set[str],
    ) -> None:
        """Replace an HTML download with a PDF when conversion succeeds."""
        suffix = dest.suffix.lower()
        if suffix in _HTML_EXTENSIONS:
            pdf_dest = dest.with_suffix(".pdf")
            if page_downloader and page_downloader.html_file_to_pdf(dest, pdf_dest):
                dest.unlink(missing_ok=True)
                if pdf_dest.suffix:
                    exts.add(pdf_dest.suffix.lstrip(".").lower())
                return
            abort_project(drpid, f"Failed to convert HTML to PDF: {dest.name}")
        if suffix and suffix not in _KEEP_EXTENSIONS and suffix != ".pdf":
            Logger.info("Downloaded file kept as-is: %s", dest.name)

    def _pdf_folder_bytes(self, folder_path: Path) -> int:
        total = 0
        for name in _PDF_NAMES:
            path = folder_path / name
            if path.is_file():
                total += path.stat().st_size
        return total


def _planned_publication_files(
    publication_files: List[PublicationFile],
) -> list[PlannedFile]:
    """Map catalog publication tuples onto shared planned files."""
    planned: list[PlannedFile] = []
    for filename, file_url, catalog_bytes in publication_files:
        planned.append(
            PlannedFile(
                relative_path=sanitize_filename(filename),
                source_url=file_url,
                size_bytes=catalog_bytes,
            )
        )
    return planned


def _bytes_after_attempt(
    folder: Path,
    files: list[PlannedFile],
    failed: set[str],
) -> int:
    """Count catalog bytes except files whose download failed."""
    total = 0
    for item in files:
        if item.relative_path in failed:
            continue
        if item.size_bytes is not None:
            total += item.size_bytes
            continue
        dest = item.destination(folder)
        if dest.is_file():
            total += dest.stat().st_size
    return total


def _deferred_notes_without_download(folder: Path, files: list[PlannedFile]) -> List[str]:
    """Return deferral notes for an inventory pass that does not download."""
    from collectors.BudgetedDownload import _budget_bytes_on_disk, _defer_notes, _is_complete, _must_defer

    downloaded = _budget_bytes_on_disk(folder)
    for index, item in enumerate(files):
        dest = item.destination(folder)
        if _is_complete(dest, item.size_bytes):
            continue
        if _must_defer(downloaded, item.size_bytes):
            return _defer_notes(files[index:])
        if item.size_bytes is not None:
            downloaded += item.size_bytes
    return []

