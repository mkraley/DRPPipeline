"""
Spot Data.gov "download" links that are really web pages.

Some catalog resources are web applications listed with a non-HTML format,
for example ``https://enviro.epa.gov/enviro/em4ef.home``. When the URL does
not name a known file type and the server answers with an HTML page, the
link is treated as an HTML resource (printed to PDF) instead of being saved
as a data file. Links with no catalog format that answer with HTML are
reference pages (DOI, GitHub, journal articles) and are skipped.

Example:
    split = split_web_page_links(downloader, files, sizes, errors)
    files, pages, skipped = split.files, split.web_pages, split.skipped
"""

from __future__ import annotations

import mimetypes
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from collectors.ContentLengthProbe import ContentLengthProbe
from collectors.DataGovMetadataExtractor import DataGovDownloadFile
from collectors.UsfsPageDownloader import UsfsPageDownloader

_HTML_CONTENT_TYPES = frozenset({"text/html", "application/xhtml+xml"})


def url_names_known_file_type(url: str) -> bool:
    """
    Return True when the URL path ends in a recognized non-HTML file type.

    Args:
        url: Catalog resource URL.

    Returns:
        True for paths such as ``report.docx`` or ``data.csv``; False for
        ``em4ef.home``, ``search.aspx``, or a path with no suffix.
    """
    guessed, _encoding = mimetypes.guess_type(urlsplit(url).path)
    return bool(guessed) and guessed not in _HTML_CONTENT_TYPES


def is_html_content_type(content_type: str | None) -> bool:
    """
    Return True when a Content-Type header names an HTML page.

    Args:
        content_type: Header value, e.g. ``text/html; charset=utf-8``.
    """
    if not isinstance(content_type, str):
        return False
    return content_type.split(";", 1)[0].strip().lower() in _HTML_CONTENT_TYPES


@dataclass
class WebPageSplit:
    """Catalog download entries sorted by what the server returned."""

    files: list[DataGovDownloadFile] = field(default_factory=list)
    web_pages: list[DataGovDownloadFile] = field(default_factory=list)
    skipped: list[DataGovDownloadFile] = field(default_factory=list)


def has_catalog_format(fmt: str, url: str) -> bool:
    """
    Return True when ``fmt`` is a real catalog format, not a page placeholder.

    The catalog Resources list shows ``FILE`` when a resource has no format,
    or the first letters of the URL ending (``1388`` for ``zenodo.13883210``).

    Args:
        fmt: Format label from JSON-LD or the Resources list badge.
        url: Resource URL.
    """
    label = fmt.strip().upper()
    if label in {"", "FILE"}:
        return False
    ending = PurePosixPath(urlsplit(url).path).suffix.lstrip(".").upper()
    return not (ending and ending.startswith(label))


def split_web_page_links(
    page_downloader: UsfsPageDownloader,
    files: list[DataGovDownloadFile],
    size_cache: dict[str, int | None],
    access_errors: dict[str, str],
) -> WebPageSplit:
    """
    Separate real download files from links that serve an HTML page.

    Only URLs without a recognized file type are probed. Probe results for
    links kept as files are cached so the size probe does not repeat them.

    Args:
        page_downloader: Playwright helper used for the HEAD probe.
        files: Catalog download entries.
        size_cache: Mutable URL-to-size map.
        access_errors: Mutable URL-to-access-error map.

    Returns:
        Files to download, labeled web pages to print, and unlabeled
        reference pages to skip.
    """
    split = WebPageSplit()
    for entry in files:
        if url_names_known_file_type(entry.url):
            split.files.append(entry)
            continue
        probe = page_downloader.probe_download(entry.url)
        if is_html_content_type(probe.content_type):
            labeled = has_catalog_format(entry.fmt, entry.url)
            target = split.web_pages if labeled else split.skipped
            target.append(entry)
            continue
        _remember_probe(entry, probe, size_cache, access_errors)
        split.files.append(entry)
    return split


def _remember_probe(
    entry: DataGovDownloadFile,
    probe: ContentLengthProbe,
    size_cache: dict[str, int | None],
    access_errors: dict[str, str],
) -> None:
    """Cache a probe outcome unless the catalog already lists the size."""
    if probe.access_error:
        access_errors[entry.url] = probe.access_error
        size_cache[entry.url] = None
        return
    if entry.size_bytes is not None:
        return
    size = probe.size_bytes
    size_cache[entry.url] = size if isinstance(size, int) and size >= 0 else None
