"""
Read USFS catalog metadata and publication links without downloading files.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from check_source.ChangeReport import CatalogFile
from collectors.UsfsMetadataExtractor import (
    infer_data_types,
    merge_usfs_metadata,
    metadata_url_for_rds_id,
    parse_data_access_links,
    parse_detail_page,
    parse_metadata_page,
    rds_id_from_source_url,
)
from utils.IcpsrGeographicNormalizer import normalize_geographic_metadata
from utils.file_utils import sanitize_filename

_HTML_SUFFIXES = {".html", ".htm"}
_METADATA_KEYS = (
    "title",
    "summary",
    "keywords",
    "time_start",
    "time_end",
    "data_types",
    "geographic_coverage",
    "principal_investigators",
)


def catalog_page_problem(html: str) -> str:
    """
    Return why ``html`` is not a usable catalog record.

    A maintenance notice or a page with no Data Access section has no file
    list. Treating that as an empty catalog marks every published file deleted.

    Args:
        html: Catalog detail page body.

    Returns:
        An error message, or empty when the page has a Data Access section.
    """
    text = html or ""
    if "Data Access" in text:
        return ""
    if "under maintenance" in text.lower():
        return "USFS catalog database is under maintenance"
    return "USFS catalog page has no Data Access section"


def metadata_url(source_url: str) -> str:
    """Return the FGDC metadata URL for a USFS catalog page."""
    rds_id = rds_id_from_source_url(source_url)
    if not rds_id:
        return ""
    return metadata_url_for_rds_id(rds_id)


def metadata_from_pages(detail_html: str, meta_html: str, source_url: str) -> dict[str, str]:
    """
    Return storage fields parsed from the detail and metadata pages.

    Args:
        detail_html: Catalog detail HTML.
        meta_html: FGDC metadata HTML. Empty when that page was not fetched.
        source_url: Catalog URL stored on the project.

    Returns:
        Non-empty metadata fields the USFS collector would write.
    """
    detail = parse_detail_page(detail_html, source_url)
    parsed = parse_metadata_page(meta_html) if meta_html else {}
    merged = merge_usfs_metadata(detail, parsed)
    data_types = infer_data_types(
        str(merged.get("title") or ""),
        str(merged.get("summary") or ""),
        meta_html,
    )
    if data_types:
        merged["data_types"] = data_types
    coverage = _geographic_coverage(parsed)
    if coverage:
        merged["geographic_coverage"] = coverage
    return {
        key: str(merged[key]).strip()
        for key in _METADATA_KEYS
        if str(merged.get(key) or "").strip()
    }


def publication_files(detail_html: str, source_url: str) -> list[CatalogFile]:
    """
    Return publication files using the same names the collector writes.

    HTML downloads are named as the PDF the collector converts them to, and
    their catalog byte size is not compared with the PDF on DataLumos.
    """
    links = parse_data_access_links(detail_html, source_url)
    files: list[CatalogFile] = []
    for filename, file_url, catalog_bytes in links.get("publication_files", []):
        safe = sanitize_filename(str(filename))
        html_download = Path(safe).suffix.lower() in _HTML_SUFFIXES
        path = str(Path(safe).with_suffix(".pdf")) if html_download else safe
        files.append(
            CatalogFile(
                relative_path=path,
                source_url=str(file_url),
                size_bytes=None if html_download else catalog_bytes,
                size_comparable=not html_download,
            )
        )
    return files


def _geographic_coverage(metadata: dict[str, Any]) -> str:
    """Map FGDC geographic fields to one coverage string."""
    places = metadata.get("place_keywords")
    place_list = [str(item) for item in places] if isinstance(places, list) else []
    box = metadata.get("bounding_box")
    geo = normalize_geographic_metadata(
        geographic_extent_description=str(metadata.get("geographic_extent_description") or ""),
        place_keywords=place_list,
        bounding_box=box if isinstance(box, dict) else None,
    )
    return geo.geographic_coverage or ""
