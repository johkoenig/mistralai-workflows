# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Shared building blocks of all workflows of this app.

Pure logic (file-name sanitizing, duplex interleaving, front/back detection)
and the shared LLM activities (front-back-check, plan-split) live here, so the
merge algorithm and the content checks exist exactly once. File naming itself
is deterministic everywhere (issue #88).
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import unicodedata
import urllib.request
from datetime import timedelta
from typing import TYPE_CHECKING, Any, cast

from mistralai import workflows
from mistralai.workflows.plugins.mistralai import get_mistral_client
from mistralai.workflows.plugins.mistralai.connectors import (
    ConnectorClient,
    connector,
)

# The env package does filesystem work at import time (root .env discovery), which the
# workflow sandbox forbids; it is first-party and side-effect-safe for workflow code,
# so its list parser is imported as a passthrough module.
with workflows.workflow.unsafe.imports_passed_through():
    from env.lists import parse_env_list


def _file_connectors_nextcloud_mcp() -> list[str]:
    """Parses the FILE_CONNECTORS_NEXTCLOUD_MCP env var into a connector list.

    The named connectors must implement the MCP for Cloud (mcp-for-nextcloud)
    file tool interface that the workflows call: files_list, files_checkout
    (expected to return download_url/uploadUrl for direct HTTP transfer),
    files_move, files_upload, files_create, files_copy, files_mkdir. Nextcloud
    alone is not enough - it is this plugin's tool set that is required
    (MCP for Cloud >= 1.0.0 provides all seven tools).

    Returns:
        list[str]: The deduplicated connector names (list-separated env var: comma,
        semicolon or whitespace); empty when the variable is unset or empty -
        then no file connector is mounted and every file workflow fails
        deterministically at its first file operation.
    """
    raw = os.environ.get("FILE_CONNECTORS_NEXTCLOUD_MCP", "")
    return list(dict.fromkeys(parse_env_list(raw)))


# file connector names from the FILE_CONNECTORS_NEXTCLOUD_MCP env var (list-separated:
# comma, semicolon or whitespace); the deployment binds the workspace secret
# file_connectors_nextcloud_mcp as this env var. Unset or empty = no file connector.
FILE_CONNECTORS_NEXTCLOUD_MCP = _file_connectors_nextcloud_mcp()
# first configured connector is the default target for empty connector inputs
# (empty string when no connector is configured)
DEFAULT_FILE_CONNECTOR = (
    FILE_CONNECTORS_NEXTCLOUD_MCP[0] if FILE_CONNECTORS_NEXTCLOUD_MCP else ""
)
file_connectors = {name: connector(name) for name in FILE_CONNECTORS_NEXTCLOUD_MCP}


def file_client(connector: str = "") -> ConnectorClient:
    """ConnectorClient for the selected file connector.

    Args:
        connector (str): Name of the connector; must be one of FILE_CONNECTORS_NEXTCLOUD_MCP
            (the slots declared via @uses_connectors). Empty string selects the
            default connector (DEFAULT_FILE_CONNECTOR).

    Returns:
        ConnectorClient: The ConnectorClient for that connector.

    Raises:
        ValueError: When the name is not a configured connector; the message
            always names FILE_CONNECTORS_NEXTCLOUD_MCP.
    """
    name = connector or DEFAULT_FILE_CONNECTOR
    if name not in file_connectors:
        configured = FILE_CONNECTORS_NEXTCLOUD_MCP or "nicht gesetzt oder leer"
        raise ValueError(
            f"unbekannter Datei-Connector {name!r}; konfiguriert via "
            f"FILE_CONNECTORS_NEXTCLOUD_MCP: {configured}"
        )
    return ConnectorClient(name)


logger = logging.getLogger("worker.workflows.util.pdf_ops")


# max chars of the combined text snippet in result actions (keeps folder-run results small)
TEXT_SNIPPET_CHARS = 6000
# Structural prefilter for front/back candidates (size ratio of the two scans).
FRONT_BACK_SIZE_RATIO_MIN = 0.5
# prefilter: back page may be at most twice as large as the front page (scan noise tolerance)
FRONT_BACK_SIZE_RATIO_MAX = 2.0
# Acceptance threshold of the front-back-check LLM activity.
FRONT_BACK_MIN_CONFIDENCE = 0.7
# technical file-name cap after sanitizing (keeps names portable)
NAME_MAX_CHARS = 80
# below this LLM confidence a split plan counts as needing input (resolve_plan)
MIN_NAMING_CONFIDENCE = 0.7
# Memory guard: parallel OCR with -j 1 per file, uniform across all workflows.
# Configurable via environment (env knob), e.g. 3-4 on stronger hardware;
# the default 2 protects small instances from OOM.
MAX_CONCURRENT_OCR = int(os.environ.get("MAX_CONCURRENT_OCR", "2"))
# parallel Ghostscript runs per worker; OOM guard like MAX_CONCURRENT_OCR (env knob)
MAX_CONCURRENT_COMPRESS = int(os.environ.get("MAX_CONCURRENT_COMPRESS", "2"))
# OCR quality heuristic (roadmap F): a page counts as empty below this many
# non-space characters; files below OCR_QUALITY_MIN_CONFIDENCE are flagged
# low_confidence in the run report (env-configurable like MAX_CONCURRENT_OCR).
OCR_EMPTY_PAGE_CHARS = 20
# confidence below this flags an OCR result as low_confidence (env knob)
OCR_QUALITY_MIN_CONFIDENCE = float(os.environ.get("OCR_QUALITY_MIN_CONFIDENCE", "0.6"))
# Vision fallback knobs (roadmap G): model, quality threshold, page cap.
PDF_VISION_MODEL = os.environ.get("PDF_VISION_MODEL", "mistral-small-latest")
# confidence below this triggers the vision fallback (env knob)
PDF_VISION_THRESHOLD = float(os.environ.get("PDF_VISION_THRESHOLD", "0.6"))
# page cap per vision pass (env knob); also the max images per Mistral request
MAX_VISION_PAGES = int(os.environ.get("MAX_VISION_PAGES", "8"))
# Vision API: max images per chat request; 3 keeps the worst-case request payload
# bounded now that images render at 300 dpi (8 would be too large per request)
VISION_MAX_IMAGES_PER_REQUEST = 3
# page render edge cap in px for vision input (safety cap for oversized pages;
# 300 dpi A4 is 3508 px, so the cap only binds on pages larger than A4)
VISION_MAX_RENDER_PX = 4000
# render resolution of the vision input in dpi (env knob); 300 dpi makes
# handwriting readable, 72 dpi (PDF points) did not
VISION_RENDER_DPI = int(os.environ.get("VISION_RENDER_DPI", "300"))
# JPEG quality of the rendered vision input (env knob); q85 keeps 300 dpi scans
# small without practical loss for scans
VISION_JPEG_QUALITY = int(os.environ.get("VISION_JPEG_QUALITY", "85"))
# max bytes streamed from one connector download URL (env knob); bounds disk use of the worker on untrusted input
MAX_DOWNLOAD_BYTES = int(os.environ.get("MAX_DOWNLOAD_BYTES", str(500 * 1024 * 1024)))
# max pages parsed per untrusted PDF (env knob); bounds pypdf CPU/memory on crafted files
MAX_PAGES = int(os.environ.get("MAX_PAGES", "2000"))
# max total extracted text chars per untrusted PDF (env knob); pypdf caps each zlib stream at 75 MB, this caps the sum across pages
MAX_TOTAL_TEXT_CHARS = int(os.environ.get("MAX_TOTAL_TEXT_CHARS", str(20_000_000)))
# max wall time of one untrusted PDF parse in the worker (env knob); the parse runs in a thread so the event loop keeps heartbeating
PDF_PARSE_TIMEOUT_S = int(os.environ.get("PDF_PARSE_TIMEOUT_S", "120"))
# Uniform storage location for secured originals of all workflows.
ORIGINALS_DIR_NAME = ".originals"
# Storage trashbin: disposal folder for consumed sources on keep_original=false
# (a dot-directory, so folder listings never descend into it; never deleted).
TRASHBIN_DIR_NAME = ".trashbin"
# archive name of the front source inside the merge backup subfolder
FRONT_FILE_NAME = "FrontPages.pdf"
# archive name of the back source inside the merge backup subfolder
BACK_FILE_NAME = "BackPages_reversed.pdf"
# transliteration for technically sanitized file names (umlauts -> ascii)
UMLAUT_MAP = {
    "ä": "ae",
    "ö": "oe",
    "ü": "ue",
    "Ä": "Ae",
    "Ö": "Oe",
    "Ü": "Ue",
    "ß": "ss",
}


def sanitize_title(title: str) -> str:
    """Cleans a title for use as a file stem.

    Strips a trailing .pdf, transliterates umlauts (UMLAUT_MAP), reduces to
    ASCII, removes path separators and collapses whitespace; capped at
    NAME_MAX_CHARS characters.

    Args:
        title (str): Raw title from the LLM or an existing file name.

    Returns:
        str: The sanitized stem; "Document" when nothing usable remains.
    """
    title = re.sub(r"\.pdf$", "", title.strip(), flags=re.IGNORECASE)
    for umlaut, replacement in UMLAUT_MAP.items():
        title = title.replace(umlaut, replacement)
    title = (
        unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    )
    title = re.sub(r'[\\/:*?"<>|]', " ", title)
    title = re.sub(r"\s+", " ", title).strip(" .")
    if len(title) > NAME_MAX_CHARS:
        title = title[:NAME_MAX_CHARS].strip(" .")
    return title or "Document"


def unique_filename(base: str, taken: set[str]) -> str:
    """Finds a free file name by adding counter suffixes.

    Args:
        base (str): Desired file name including extension.
        taken (set[str]): Names already present in the target folder.

    Returns:
        str: base when free, otherwise "<stem>_2.<ext>", "<stem>_3.<ext>", ...
    """
    if base not in taken:
        return base
    stem, _, ext = base.rpartition(".")
    counter = 2
    while f"{stem}_{counter}.{ext}" in taken:
        counter += 1
    return f"{stem}_{counter}.{ext}"


def interleave_order(page_count: int) -> list[tuple[str, int]]:
    """Page interleave order for a duplex merge.

    Args:
        page_count (int): Number of pages per side (front and back are equal).

    Returns:
        list[tuple[str, int]]: List of ("front" | "back", 0-based page index): front page i is always
        followed by back page page_count-1-i, because the back stack was
        scanned in reverse order.
    """
    order: list[tuple[str, int]] = []
    for i in range(page_count):
        order.append(("front", i))
        order.append(("back", page_count - 1 - i))
    return order


# scanner output pattern: Scan.pdf or ScanNNNN.pdf (NNNN = scan number, drives ordering/pairing)
SCAN_NAME_RE = re.compile(r"^Scan(\d{4})?\.pdf$", re.IGNORECASE)
# file-name suffix convention (issue #221): one separator everywhere - underscore, all lowercase
PROCESSED_SUFFIX = "_processed"
MERGED_SUFFIX = "_merged"


def processed_name(stem: str) -> str:
    """Final name of an orchestrator-processed file.

    Args:
        stem (str): Stem of the original file name.

    Returns:
        str: "<stem>_processed.pdf".
    """
    return f"{stem}{PROCESSED_SUFFIX}.pdf"


def merged_processed_name(stem: str) -> str:
    """Final name of a merged front/back pair after orchestrator processing.

    Args:
        stem (str): Stem of the original (front) file name.

    Returns:
        str: "<stem>_merged_processed.pdf".
    """
    return f"{stem}{MERGED_SUFFIX}{PROCESSED_SUFFIX}.pdf"


def pages_part_name(stem: str, start: int, end: int, page_count: int) -> str:
    """Deterministic split-part name from the page range (hyphen keeps the range readable).

    Args:
        stem (str): Stem of the original file name.
        start (int): First page of the part (1-based).
        end (int): Last page of the part (1-based, inclusive).
        page_count (int): Total page count of the source PDF; the page numbers are
            zero-padded to at least 2 digits, to 3 digits for >= 100 pages.

    Returns:
        str: "<stem>_01-05.pdf" with zero-padded page numbers.
    """
    width = max(2, len(str(page_count)))
    return f"{stem}_{start:0{width}d}-{end:0{width}d}.pdf"


def scan_order(name: str) -> int | None:
    """Extracts the scan number from a scanner file name.

    Args:
        name (str): File name, e.g. "Scan.pdf" or "Scan0042.pdf".

    Returns:
        int | None: The scan number (Scan.pdf counts as the first, -1); None when the name
        does not match SCAN_NAME_RE.
    """
    match = SCAN_NAME_RE.match(name)
    if not match:
        return None
    digits = match.group(1)
    return -1 if digits is None else int(digits)


def merged_scan_name(orders: list[int]) -> str:
    """Intermediate file name of a merged front/back pair.

    Scan_merged_<N>.pdf with N = the larger scan number of the pair, so there is
    always a number (also for a pair with Scan.pdf). Does not match
    SCAN_NAME_RE, so merged files are not picked up as new scans on later runs.

    Args:
        orders (list[int]): Scan numbers (scan_order values) of the pair.

    Returns:
        str: The intermediate merged file name.
    """
    return f"Scan_merged_{max(orders):04d}.pdf"


def detect_front_back(
    files: list[dict[str, Any]],
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Finds candidate front/back pairs among scans (structural prefilter).

    Consecutive scans in scan order are paired when their page counts are equal
    and non-zero, their sizes are non-zero with a ratio within
    FRONT_BACK_SIZE_RATIO_MIN..FRONT_BACK_SIZE_RATIO_MAX, and both have a text
    layer. Deliberately name-independent and without lexical text comparison:
    the content decision happens afterwards via the front-back-check LLM
    activity on these candidates.

    Args:
        files (list[dict[str, Any]]): Scan dicts with the keys order, path, page_count, size, has_text
            (as built by list_scan_files / analyze_scan_file).

    Returns:
        list[tuple[dict[str, Any], dict[str, Any]]]: List of (front, back) dict pairs; each scan appears in at most one pair.
    """
    ordered = sorted(files, key=lambda f: f["order"])
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    consumed: set[str] = set()
    for i in range(len(ordered) - 1):
        first, second = ordered[i], ordered[i + 1]
        if first["path"] in consumed or second["path"] in consumed:
            continue
        if first["page_count"] == 0 or first["page_count"] != second["page_count"]:
            continue
        if first["size"] == 0 or second["size"] == 0:
            continue
        ratio = first["size"] / second["size"]
        if not FRONT_BACK_SIZE_RATIO_MIN <= ratio <= FRONT_BACK_SIZE_RATIO_MAX:
            continue
        if not first["has_text"] or not second["has_text"]:
            continue
        pairs.append((first, second))
        consumed.update({first["path"], second["path"]})
    return pairs


def merge_texts(front_text: str, back_text: str) -> str:
    """Combines front and back page text into the unit's joint text.

    In a duplex scan the back pages are in reverse page order; their lines are
    inverted before concatenation. Empty halves drop out. Used by the
    orchestrator for the merged unit's downstream text (split planning,
    vision fallback) - never for naming.

    Args:
        front_text (str): Combined text of the front pages (in scan order).
        back_text (str): Combined text of the back pages (in reverse order).

    Returns:
        str: The combined text (front block, then reversed back block).
    """
    back_lines = back_text.strip().splitlines()[::-1]
    parts = [front_text.strip(), "\n".join(back_lines)]
    return "\n\n".join(part for part in parts if part)


def unwrap_tool_result(result: Any) -> Any:
    """Unwraps a tool response into Python data.

    Handles JSON strings, structuredContent and text content blocks.

    Args:
        result (Any): Raw tool result of any type.

    Returns:
        Any: The parsed Python object; the input itself when nothing matches.
    """
    if isinstance(result, str):
        try:
            return json.loads(result)
        except json.JSONDecodeError:
            return result
    if isinstance(result, dict):
        structured = result.get("structuredContent")
        if structured is not None:
            return structured
        content = result.get("content")
        if isinstance(content, list):
            for item in content:
                if (
                    isinstance(item, dict)
                    and item.get("type") == "text"
                    and "text" in item
                ):
                    try:
                        return json.loads(item["text"])
                    except (json.JSONDecodeError, TypeError):
                        return item["text"]
        return result
    return result


async def nc_call(nc: ConnectorClient, tool: str, arguments: dict[str, Any]) -> Any:
    """Runs a Nextcloud tool call and unwraps its response.

    Args:
        nc (ConnectorClient): ConnectorClient of the file connector.
        tool (str): Tool name, e.g. "files_list".
        arguments (dict[str, Any]): Tool arguments dict.

    Returns:
        Any: The unwrapped tool result (see unwrap_tool_result).
    """
    return unwrap_tool_result(await nc.call_tool(tool_name=tool, arguments=arguments))


def pick_url(payload: dict[str, Any], *keys: str) -> str:
    """Returns the first non-empty URL field of a payload.

    Args:
        payload (dict[str, Any]): Tool result dict that holds a URL under one of the keys.
        *keys (str): Candidate field names, tried in order; original and lowercased
            key spellings are both checked (case-insensitive).

    Returns:
        str: The first non-empty URL value.

    Raises:
        ValueError: When none of the keys holds a value.
    """
    for key in keys:
        if payload.get(key):
            return cast("str", payload[key])
    lowered = {str(k).lower(): v for k, v in payload.items()}
    for key in keys:
        if lowered.get(key.lower()):
            return cast("str", lowered[key.lower()])
    raise ValueError(f"no URL field {keys} in {sorted(payload)}")


def _allowed_url_hosts() -> frozenset[str]:
    """Parses FILE_CONNECTOR_URL_HOSTS into a set (case-insensitive).

    The variable accepts list separators: comma, semicolon or whitespace.

    Returns:
        frozenset[str]: The allowed URL hosts; empty frozenset when the variable is unset (https-only mode).
    """
    raw = os.environ.get("FILE_CONNECTOR_URL_HOSTS", "")
    return frozenset(host.lower() for host in parse_env_list(raw))


def _resolve_host(host: str, port: int) -> list[str]:
    """Resolves a host name to its IP addresses (blocking; called in worker threads only).

    Args:
        host (str): The DNS name to resolve.
        port (int): The port (part of the getaddrinfo service argument).

    Returns:
        list[str]: The sorted, deduplicated list of resolved IP address strings.
    """
    import socket

    return sorted(
        {
            str(info[4][0])
            for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        }
    )


def _check_public_host(host: str, port: int, resolver: Any = None) -> None:
    """Rejects a host that is or resolves to a non-public address (SSRF guard, #202).

    IP literals are checked directly; DNS names are resolved once and rejected when
    any resolved address is not globally routable (loopback, RFC1918, link-local
    incl. cloud metadata 169.254.0.0/16, multicast, reserved, unspecified).

    Args:
        host (str): The lowercase URL hostname.
        port (int): The effective port of the URL.
        resolver (Any): Host -> addresses function (injectable for tests); defaults to DNS
            via :func:`_resolve_host`.

    Raises:
        ValueError: When the host is or resolves to a non-public address, or does
            not resolve. The host name may appear in the message; the URL never does.
    """
    import ipaddress

    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not literal.is_global:
            raise ValueError(
                f"connector URL host {host!r} is not a public, globally routable address"
            )
        return
    resolve = resolver or _resolve_host
    addresses = resolve(host, port)
    if not addresses:
        raise ValueError(f"connector URL host {host!r} does not resolve")
    for address in addresses:
        if not ipaddress.ip_address(address).is_global:
            raise ValueError(
                f"connector URL host {host!r} resolves to a non-public address; "
                "fetch blocked"
            )


def check_connector_url(url: str, resolver: Any = None) -> None:
    """Validates a connector-returned URL before it is fetched.

    Downloads/uploads must use https (urllib would otherwise also read file://
    URLs); when FILE_CONNECTOR_URL_HOSTS is set, the URL host must be listed in it;
    and the target must be public - IP literals are checked directly and DNS names
    are resolved, rejecting any non-public address, so internal services and cloud
    metadata stay unreachable (#202).

    Args:
        url (str): URL from a files_checkout / files_upload result (see pick_url).
        resolver (Any): Host -> addresses function for the public-host check (injectable
            for tests); defaults to DNS via :func:`_resolve_host`.

    Raises:
        ValueError: On a non-https scheme, a host outside the allowlist, or a
            non-public target. The URL itself is never part of the error message
            (signed URLs carry secrets).
    """
    import urllib.parse

    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https":
        raise ValueError(f"connector URL must use https, got scheme {parts.scheme!r}")
    allowed = _allowed_url_hosts()
    host = (parts.hostname or "").lower()
    if allowed and host not in allowed:
        raise ValueError(
            f"connector URL host {host!r} is not in FILE_CONNECTOR_URL_HOSTS"
        )
    try:
        port = parts.port or 443
    except ValueError:
        port = 443
    _check_public_host(host, port, resolver)


def _connector_opener() -> urllib.request.OpenerDirector:
    """Builds the opener for connector URLs: https handler plus a re-validating redirect handler (#202).

    urllib follows http/https/ftp redirects by default; the handler built here
    re-validates every redirect target with check_connector_url (https + allowlist +
    public host), so a redirect can never lead to an internal or non-https target.
    The handler class is defined here, not at module level: the workflow sandbox
    restricts subclassing urllib handler classes during module import.

    Returns:
        urllib.request.OpenerDirector: An OpenerDirector with the re-validating redirect handler and HTTPSHandler.
    """
    import urllib.request

    class _ConnectorRedirectHandler(urllib.request.HTTPRedirectHandler):
        """Redirect handler that re-validates every hop with check_connector_url."""

        def redirect_request(
            self,
            req: urllib.request.Request,
            fp: Any,
            code: int,
            msg: str,
            headers: Any,
            newurl: str,
        ) -> urllib.request.Request | None:
            """Re-validates the redirect target, then delegates to the stdlib handler.

            Raises ValueError when the redirect target fails check_connector_url; the
            fetch aborts instead of following the hop.

            Args:
                req (urllib.request.Request): The original request.
                fp (Any): The file-like object, passed through to the stdlib handler.
                code (int): The HTTP status code of the redirect.
                msg (str): The HTTP status message of the redirect.
                headers (Any): The response headers of the redirect.
                newurl (str): The redirect target URL.

            Returns:
                urllib.request.Request | None: The redirect request from the stdlib
                    handler, or None when it decides not to redirect.
            """
            check_connector_url(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    return urllib.request.build_opener(
        _ConnectorRedirectHandler, urllib.request.HTTPSHandler
    )


def http_get(url: str, dest: str) -> None:
    """Streams a URL to a local file, capped at MAX_DOWNLOAD_BYTES.

    Args:
        url (str): Download URL (from a files_checkout result; see pick_url).
        dest (str): Local destination path.

    Returns:
        None: The file is written to dest (open timeout: 300 s). Redirects are
        followed only to re-validated https targets (see _ConnectorRedirectHandler).

    Raises:
        Exception: When the download or a redirect target fails; the partial dest
            file is removed again.
        ValueError: When the download exceeds MAX_DOWNLOAD_BYTES; dest is removed
            again.
    """
    check_connector_url(url)
    try:
        with (
            _connector_opener().open(url, timeout=300) as response,
            open(dest, "wb") as out,
        ):
            remaining = MAX_DOWNLOAD_BYTES
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                if len(chunk) > remaining:
                    raise ValueError(
                        f"download exceeds MAX_DOWNLOAD_BYTES={MAX_DOWNLOAD_BYTES}"
                    )
                out.write(chunk)
                remaining -= len(chunk)
    except Exception:
        if os.path.exists(dest):
            os.unlink(dest)
        raise


def http_put(url: str, src: str) -> None:
    """Uploads a local file via HTTP PUT (octet stream).

    Raises ValueError when check_connector_url rejects the URL.

    Args:
        url (str): Upload URL (from a files_upload / files_checkout result).
        src (str): Local file to upload.

    Returns:
        None: Urlopen timeout: 600 s.
    """
    import urllib.request

    check_connector_url(url)
    with open(src, "rb") as handle:
        data = handle.read()
    request = urllib.request.Request(
        url,
        data=data,
        method="PUT",
        headers={"Content-Type": "application/octet-stream"},
    )
    with _connector_opener().open(request, timeout=600) as response:
        response.read()


def extract_texts(pdf_path: str) -> tuple[list[str], int]:
    """Reads page texts and page count of a local PDF, capped at MAX_PAGES / MAX_TOTAL_TEXT_CHARS.

    Args:
        pdf_path (str): Local path of the PDF.

    Returns:
        tuple[list[str], int]: Tuple (page_texts, page_count); individual page texts may be empty.

    Raises:
        ValueError: When the PDF is encrypted, has more than MAX_PAGES pages, or
            the extracted text exceeds MAX_TOTAL_TEXT_CHARS.
    """
    from pypdf import PdfReader

    reader = PdfReader(pdf_path)
    if reader.is_encrypted:
        raise ValueError("PDF is encrypted")
    page_count = len(reader.pages)
    if page_count > MAX_PAGES:
        raise ValueError(
            f"PDF has too many pages: {page_count} > MAX_PAGES={MAX_PAGES}"
        )
    pages: list[str] = []
    total_chars = 0
    for page in reader.pages:
        text = page.extract_text() or ""
        total_chars += len(text)
        if total_chars > MAX_TOTAL_TEXT_CHARS:
            raise ValueError(
                f"extracted text exceeds MAX_TOTAL_TEXT_CHARS={MAX_TOTAL_TEXT_CHARS}"
            )
        pages.append(text)
    return pages, page_count


async def extract_texts_bounded(pdf_path: str) -> tuple[list[str], int]:
    """extract_texts in a worker thread with a PDF_PARSE_TIMEOUT_S deadline.

    Keeps the event loop (and the activity heartbeats) responsive while an
    untrusted PDF is parsed. Raises TimeoutError when the parse exceeds the
    deadline and ValueError from extract_texts (encrypted or over the caps).

    Args:
        pdf_path (str): Local path of the PDF.

    Returns:
        tuple[list[str], int]: The extract_texts result.
    """
    return await asyncio.wait_for(
        asyncio.to_thread(extract_texts, pdf_path), timeout=PDF_PARSE_TIMEOUT_S
    )


def pdf_page_count(pdf_path: str) -> int:
    """Page count of a local PDF, capped at MAX_PAGES.

    Cheaper than extract_texts: only the page tree is parsed, no per-page text
    extraction - used where only the count matters (e.g. merge pair checks).

    Args:
        pdf_path (str): Local path of the PDF.

    Returns:
        int: The page count.

    Raises:
        ValueError: When the PDF is encrypted or has more than MAX_PAGES pages.
    """
    from pypdf import PdfReader

    reader = PdfReader(pdf_path)
    if reader.is_encrypted:
        raise ValueError("PDF is encrypted")
    page_count = len(reader.pages)
    if page_count > MAX_PAGES:
        raise ValueError(
            f"PDF has too many pages: {page_count} > MAX_PAGES={MAX_PAGES}"
        )
    return page_count


async def pdf_page_count_bounded(pdf_path: str) -> int:
    """pdf_page_count in a worker thread with a PDF_PARSE_TIMEOUT_S deadline.

    Keeps the event loop (and the activity heartbeats) responsive while an
    untrusted PDF is parsed. Raises TimeoutError when the parse exceeds the
    deadline and ValueError from pdf_page_count (encrypted or over the cap).

    Args:
        pdf_path (str): Local path of the PDF.

    Returns:
        int: The pdf_page_count result.
    """
    return await asyncio.wait_for(
        asyncio.to_thread(pdf_page_count, pdf_path), timeout=PDF_PARSE_TIMEOUT_S
    )


def merge_pdf_files(front_path: str, back_path: str, out_path: str) -> int:
    """Interleaves front and back pages into one PDF.

    Raises ValueError when an input is encrypted or unreadable (pypdf).

    Args:
        front_path (str): Local front PDF (pages in scan order).
        back_path (str): Local back PDF (pages in reverse scan order).
        out_path (str): Local output path to write.

    Returns:
        int: The total page count of the merged PDF (2x the front page count).
    """
    from pypdf import PdfReader, PdfWriter

    front_reader = PdfReader(front_path)
    back_reader = PdfReader(back_path)
    page_count = len(front_reader.pages)
    writer = PdfWriter()
    for side, index in interleave_order(page_count):
        reader = front_reader if side == "front" else back_reader
        writer.add_page(reader.pages[index])
    with open(out_path, "wb") as handle:
        writer.write(handle)
    return 2 * page_count


def concat_pdf_files(
    paths: list[str], out_path: str
) -> tuple[int, list[tuple[int, int]]]:
    """Concatenates PDFs in the given order (no interleaving).

    Args:
        paths (list[str]): Local input PDFs; the list order is the page order of the result.
        out_path (str): Local output path to write.

    Returns:
        tuple[int, list[tuple[int, int]]]: Tuple (total page count, per-input 1-based page ranges of the result),
        e.g. [(1, 3), (4, 7)] for two inputs with 3 and 4 pages.

    Raises:
        ValueError: When an input is encrypted.
    """
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    ranges: list[tuple[int, int]] = []
    start = 1
    for path in paths:
        reader = PdfReader(path)
        if reader.is_encrypted:
            raise ValueError(f"PDF is encrypted: {path}")
        count = len(reader.pages)
        for page in reader.pages:
            writer.add_page(page)
        ranges.append((start, start + count - 1))
        start += count
    with open(out_path, "wb") as handle:
        writer.write(handle)
    return start - 1, ranges


def originals_dir(folder: str, workflow: str) -> str:
    """Uniform storage location for secured originals.

    <folder>/.originals/<workflow>. Whether a further subfolder per file is
    created below it depends on the workflow (pdf-split and
    pdf-duplex-merge use one, pdf-ocr and pdf-scanner-processor park the
    file directly), so repeated runs never overwrite anything.

    Args:
        folder (str): Nextcloud folder of the source file.
        workflow (str): Workflow name; used as the subfolder under .originals.

    Returns:
        str: The .originals path for this workflow.
    """
    return f"{folder.rstrip('/')}/{ORIGINALS_DIR_NAME}/{workflow}"


def is_hidden_dir(name: str) -> bool:
    """Whether a folder name is a dot-directory (skipped by all folder listings).

    Args:
        name (str): Folder name (not path).

    Returns:
        bool: True when the name starts with "." (.originals, .trashbin, ...).
    """
    return name.startswith(".")


def trashbin_dir(folder: str) -> str:
    """Trashbin folder of a working folder (flat disposal layout).

    Args:
        folder (str): Nextcloud working folder.

    Returns:
        str: <folder>/.trashbin.
    """
    return f"{folder.rstrip('/')}/{TRASHBIN_DIR_NAME}"


async def move_to_trashbin(nc: ConnectorClient, from_path: str, folder: str) -> str:
    """Moves a consumed source file into the folder's trashbin (never deletes).

    Flat layout with collision suffix _2, _3, ...; never overwrites.

    Args:
        nc (ConnectorClient): ConnectorClient of the file connector.
        from_path (str): Source path in Nextcloud.
        folder (str): Working folder whose trashbin receives the file.

    Returns:
        str: The trashbin path the file was moved to.
    """
    dest_root = trashbin_dir(folder)
    await ensure_folder(nc, dest_root)
    name = os.path.basename(from_path)
    taken = await list_names(nc, dest_root)
    dest = f"{dest_root}/{unique_filename(name, taken)}"
    await nc_call(
        nc,
        "files_move",
        {"from": from_path, "to": dest, "confirm": True, "confirm_shared": True},
    )
    return dest


def listing_entries(result: Any) -> list[Any]:
    """Extracts the file list (first level) from a files_list result.

    Args:
        result (Any): Raw files_list result (a list, or a dict containing a list).

    Returns:
        list[Any]: The list of entries; empty list when none is found.
    """
    return (
        result
        if isinstance(result, list)
        else next((v for v in result.values() if isinstance(v, list)), [])
    )


async def ensure_folder(nc: ConnectorClient, path: str) -> None:
    """Creates a folder including intermediate folders.

    Args:
        nc (ConnectorClient): ConnectorClient of the file connector.
        path (str): Folder path to create; an existing folder is fine.

    Returns:
        None: Mkdir errors are logged at debug level and ignored.
    """
    try:
        await nc_call(
            nc, "files_mkdir", {"path": path, "confirm": True, "confirm_shared": True}
        )
    # EG-COD-40 trust boundary: best-effort helper by design; mkdir errors are debug-logged and ignored (issues #276, #299)
    except Exception as exc:  # noqa: BLE001
        logger.debug("files_mkdir %s skipped (probably exists): %s", path, exc)


async def list_names(nc: ConnectorClient, folder: str) -> set[str]:
    """Lists the first-level names of a folder.

    Args:
        nc (ConnectorClient): ConnectorClient of the file connector.
        folder (str): Folder path.

    Returns:
        set[str]: Set of entry names; empty set when the folder does not exist (yet).
    """
    try:
        listing = await nc_call(nc, "files_list", {"path": folder})
    # EG-COD-40 trust boundary: best-effort helper by design; listing errors yield an empty set (issues #276, #299)
    except Exception:  # noqa: BLE001
        return set()
    return {
        cast("str", entry.get("name"))
        for entry in listing_entries(listing)
        if isinstance(entry, dict) and entry.get("name")
    }


async def park_original(
    nc: ConnectorClient, from_path: str, originals_root: str
) -> str:
    """Copies a file into the .originals backup folder under its own name.

    Never overwrites: on a name collision the backup gets a _2, _3, ... suffix.
    Used by workflows that keep the source in place (rename, OCR overwrite), so
    the original is copied, not moved.

    Args:
        nc (ConnectorClient): ConnectorClient of the file connector.
        from_path (str): Source path in Nextcloud.
        originals_root (str): Backup folder (see originals_dir).

    Returns:
        str: The path of the created backup copy.
    """
    await ensure_folder(nc, originals_root)
    name = os.path.basename(from_path)
    taken = await list_names(nc, originals_root)
    dest = f"{originals_root.rstrip('/')}/{unique_filename(name, taken)}"
    await nc_call(
        nc,
        "files_copy",
        {"from": from_path, "to": dest, "confirm": True, "confirm_shared": True},
    )
    return dest


def part_ranges(page_count: int, split_at: list[int]) -> list[tuple[int, int]]:
    """Computes 1-based inclusive page ranges per part from split points.

    Args:
        page_count (int): Total page count of the PDF.
        split_at (list[int]): Page numbers AFTER which to split; [2, 4] on 8 pages yields
            parts 1-2, 3-4, 5-8.

    Returns:
        list[tuple[int, int]]: List of (start, end) tuples, 1-based and inclusive.

    Raises:
        ValueError: On empty input, non-ascending or duplicate values, or split
            points outside the document (1 .. page_count-1).
    """
    if not isinstance(split_at, (list, tuple)) or not split_at:
        raise ValueError("split_at missing: provide at least one split point")
    cuts = [int(cut) for cut in split_at]
    if sorted(set(cuts)) != cuts:
        raise ValueError("split_at must be ascending and free of duplicates")
    for cut in cuts:
        if cut < 1 or cut >= page_count:
            raise ValueError(
                "split points must lie between page 1 and page "
                f"{page_count - 1} (PDF has {page_count} pages)"
            )
    ranges: list[tuple[int, int]] = []
    start = 1
    for cut in cuts:
        ranges.append((start, cut))
        start = cut + 1
    ranges.append((start, page_count))
    return ranges


def split_pdf_into_ranges(
    pdf_path: str, ranges: list[tuple[int, int]], out_paths: list[str]
) -> None:
    """Writes one PDF per page range.

    Args:
        pdf_path (str): Local source PDF.
        ranges (list[tuple[int, int]]): (start, end) tuples, 1-based inclusive (see part_ranges).
        out_paths (list[str]): Output path per range; must match ranges in length.

    Returns:
        None: The part PDFs are written to out_paths.

    Raises:
        ValueError: When the lengths differ or the source is encrypted.
    """
    from pypdf import PdfReader, PdfWriter

    if len(ranges) != len(out_paths):
        raise ValueError("ranges and out_paths must have the same length")
    reader = PdfReader(pdf_path)
    if reader.is_encrypted:
        raise ValueError("PDF is encrypted")
    for (start, end), out_path in zip(ranges, out_paths):
        writer = PdfWriter()
        for index in range(start - 1, end):
            writer.add_page(reader.pages[index])
        with open(out_path, "wb") as handle:
            writer.write(handle)


# pdf-resize vocabulary and page sizes (issues #230, #231)
# target page sizes in mm, portrait orientation (Letter = 8.5x11 in)
PAGE_SIZES_MM = {
    "A3": (297.0, 420.0),
    "A4": (210.0, 297.0),
    "A5": (148.0, 210.0),
    "Letter": (215.9, 279.4),
}
RESIZE_TARGET_SIZES = ("A3", "A4", "A5", "Letter", "custom")
RESIZE_ORIENTATIONS = ("auto", "portrait", "landscape")
RESIZE_SCALE_MODES = ("none", "shrink", "fit")
# PDF points per millimetre (1 pt = 1/72 in, 1 in = 25.4 mm)
PT_PER_MM = 72.0 / 25.4


def resolve_target_frame_mm(
    target_size: str,
    orientation: str,
    width_mm: float,
    height_mm: float,
    visible_w_mm: float,
    visible_h_mm: float,
) -> tuple[float, float]:
    """Visible target frame (W, H) in mm of one page for pdf-resize.

    Args:
        target_size (str): One of RESIZE_TARGET_SIZES; "custom" uses width_mm/height_mm.
        orientation (str): "auto" applies the named size in the orientation of the page
            (visible_w_mm/visible_h_mm decide portrait vs landscape), "portrait" and
            "landscape" force the frame orientation. Ignored for "custom".
        width_mm (float): Custom frame width in mm (only for target_size "custom").
        height_mm (float): Custom frame height in mm (only for target_size "custom").
        visible_w_mm (float): Effective visible width of the page in mm (MediaBox under
            consideration of /Rotate).
        visible_h_mm (float): Effective visible height of the page in mm.

    Returns:
        tuple[float, float]: Tuple (target_w_mm, target_h_mm) of the visible frame.
    """
    if target_size == "custom":
        return (float(width_mm), float(height_mm))
    base_w, base_h = PAGE_SIZES_MM[target_size]
    if orientation == "portrait":
        return (base_w, base_h)
    if orientation == "landscape":
        return (base_h, base_w)
    # auto: the target size is applied in the orientation of the page
    return (base_w, base_h) if visible_w_mm <= visible_h_mm else (base_h, base_w)


def resize_scale_factor(
    mode: str,
    visible_w_pt: float,
    visible_h_pt: float,
    target_w_pt: float,
    target_h_pt: float,
) -> float:
    """Uniform per-page scale factor of one pdf-resize scale mode.

    Args:
        mode (str): One of RESIZE_SCALE_MODES: "none" never scales, "shrink" shrinks
            just enough to fit (factor <= 1, only on overflow), "fit" scales until
            the content fills the frame in one dimension (factor may be > 1).
        visible_w_pt (float): Effective visible width of the page in pt.
        visible_h_pt (float): Effective visible height of the page in pt.
        target_w_pt (float): Target frame width in pt (visible).
        target_h_pt (float): Target frame height in pt (visible).

    Returns:
        float: The uniform scale factor (never distorts: one factor per page).
    """
    if mode == "none":
        return 1.0
    if mode == "shrink":
        return min(1.0, target_w_pt / visible_w_pt, target_h_pt / visible_h_pt)
    return max(target_w_pt / visible_w_pt, target_h_pt / visible_h_pt)


def resize_pdf(
    pdf_path: str,
    out_path: str,
    target_size: str,
    orientation: str,
    width_mm: float,
    height_mm: float,
    scale: str,
) -> list[dict[str, Any]]:
    """Resizes every page of a PDF to the target frame (pdf-resize core).

    Sets MediaBox and CropBox of every page to the target frame and applies one
    uniform transformation matrix per page (scale + centering translation), so
    vectors, text and embedded images are transformed, never re-rastered; the
    text layer survives in every mode. Content extending beyond the new frame
    stays physically in the file and is only cut off in presentation. The /Rotate
    of a page is kept; the frame is computed in the page's unrotated user space
    so the visible (post-rotation) frame matches the target.

    Args:
        pdf_path (str): Local source PDF.
        out_path (str): Local output path to write.
        target_size (str): One of RESIZE_TARGET_SIZES; "custom" uses width_mm/height_mm.
        orientation (str): One of RESIZE_ORIENTATIONS (ignored for "custom").
        width_mm (float): Custom frame width in mm (only for target_size "custom").
        height_mm (float): Custom frame height in mm (only for target_size "custom").
        scale (str): One of RESIZE_SCALE_MODES.

    Returns:
        list[dict[str, Any]]: Per-page details (1-based "page", visible "size_before"/"size_after" in mm
        as [w, h], applied "offset" in mm as [tx, ty] in the unrotated page
        coordinate system, and "scale_factor" for the shrink/fit modes).

    Raises:
        ValueError: When the PDF is encrypted or has more than MAX_PAGES pages.
    """
    from pypdf import PdfReader, PdfWriter, Transformation
    from pypdf.generic import RectangleObject

    reader = PdfReader(pdf_path)
    if reader.is_encrypted:
        raise ValueError("PDF is encrypted")
    page_count = len(reader.pages)
    if page_count > MAX_PAGES:
        raise ValueError(
            f"PDF has too many pages: {page_count} > MAX_PAGES={MAX_PAGES}"
        )
    writer = PdfWriter()
    details: list[dict[str, Any]] = []
    for index in range(page_count):
        page = writer.add_page(reader.pages[index])
        swap = (int(page.rotation or 0) % 360) % 180 == 90
        box = page.mediabox
        x0, y0 = float(box.left), float(box.bottom)
        user_w0, user_h0 = float(box.width), float(box.height)
        # effective visible size: /Rotate 90/270 swaps the axes
        visible_w_pt = user_h0 if swap else user_w0
        visible_h_pt = user_w0 if swap else user_h0
        target_w_mm, target_h_mm = resolve_target_frame_mm(
            target_size,
            orientation,
            width_mm,
            height_mm,
            visible_w_pt / PT_PER_MM,
            visible_h_pt / PT_PER_MM,
        )
        target_w_pt = target_w_mm * PT_PER_MM
        target_h_pt = target_h_mm * PT_PER_MM
        # the frame is set in user space; /Rotate applies on top of it
        user_w = target_h_pt if swap else target_w_pt
        user_h = target_w_pt if swap else target_h_pt
        factor = resize_scale_factor(
            scale, visible_w_pt, visible_h_pt, target_w_pt, target_h_pt
        )
        # center the scaled old frame on the new frame (symmetric margins)
        tx = user_w / 2 - factor * (x0 + user_w0 / 2)
        ty = user_h / 2 - factor * (y0 + user_h0 / 2)
        page.add_transformation(Transformation(ctm=(factor, 0.0, 0.0, factor, tx, ty)))
        page.mediabox = RectangleObject([0.0, 0.0, user_w, user_h])
        page.cropbox = RectangleObject([0.0, 0.0, user_w, user_h])
        detail: dict[str, Any] = {
            "page": index + 1,
            "size_before": [
                round(visible_w_pt / PT_PER_MM, 2),
                round(visible_h_pt / PT_PER_MM, 2),
            ],
            "size_after": [round(target_w_mm, 2), round(target_h_mm, 2)],
            "offset": [round(tx / PT_PER_MM, 2), round(ty / PT_PER_MM, 2)],
        }
        if scale in ("shrink", "fit"):
            detail["scale_factor"] = round(factor, 6)
        details.append(detail)
    with open(out_path, "wb") as handle:
        writer.write(handle)
    return details


async def resize_pdf_bounded(
    pdf_path: str,
    out_path: str,
    target_size: str,
    orientation: str,
    width_mm: float,
    height_mm: float,
    scale: str,
) -> list[dict[str, Any]]:
    """resize_pdf in a worker thread with a PDF_PARSE_TIMEOUT_S deadline.

    Keeps the event loop (and the activity heartbeats) responsive while an
    untrusted PDF is parsed and rewritten. Raises TimeoutError when the parse
    exceeds the deadline and ValueError from resize_pdf (encrypted or over the
    cap).

    Args:
        pdf_path (str): Local source PDF.
        out_path (str): Local output path to write.
        target_size (str): One of RESIZE_TARGET_SIZES.
        orientation (str): One of RESIZE_ORIENTATIONS.
        width_mm (float): Custom frame width in mm (only for target_size "custom").
        height_mm (float): Custom frame height in mm (only for target_size "custom").
        scale (str): One of RESIZE_SCALE_MODES.

    Returns:
        list[dict[str, Any]]: The resize_pdf result (per-page details).
    """
    return await asyncio.wait_for(
        asyncio.to_thread(
            resize_pdf,
            pdf_path,
            out_path,
            target_size,
            orientation,
            width_mm,
            height_mm,
            scale,
        ),
        timeout=PDF_PARSE_TIMEOUT_S,
    )


# pdf-rotate vocabulary (issue #229)
# closed set of accepted rotation values in degrees; -90 is the alias for 270 (rotate left)
ROTATION_VALUES = (-90, 90, 180, 270)


def rotate_pdf(
    pdf_path: str,
    out_path: str,
    pages: list[int],
    rotation: int,
) -> list[dict[str, Any]]:
    """Rotates the selected pages of a PDF by the given degrees (pdf-rotate core).

    Metadata-only: the /Rotate value of every selected page is increased by
    rotation modulo 360 and kept in the canonical positive range 0..270
    (((existing + rotation) % 360 + 360) % 360). Content streams, the text
    layer and OCR results stay untouched, so the operation is fully reversible
    by applying the inverse rotation (90 <-> 270, 180 <-> 180).

    Args:
        pdf_path (str): Local source PDF.
        out_path (str): Local output path to write.
        pages (list[int]): 1-based page numbers to rotate; empty means all pages.
        rotation (int): One of ROTATION_VALUES (-90, 90, 180, 270).

    Returns:
        list[dict[str, Any]]: Per-page details (1-based "page", "rotate_before" and "rotate_after"
        in degrees, both in the canonical range 0..270) for every page of the
        document, selected or not.

    Raises:
        TypeError: When a selected page number is not an integer.
        ValueError: When the PDF is encrypted, has more than MAX_PAGES pages,
            or a selected page number lies outside 1..page_count (hard error,
            never a silent no-op).
    """
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(pdf_path)
    if reader.is_encrypted:
        raise ValueError("PDF is encrypted")
    page_count = len(reader.pages)
    if page_count > MAX_PAGES:
        raise ValueError(
            f"PDF has too many pages: {page_count} > MAX_PAGES={MAX_PAGES}"
        )
    selected = set(pages) if pages else set(range(1, page_count + 1))
    for number in sorted(selected):
        if not isinstance(number, int) or isinstance(number, bool):
            raise TypeError(f"page numbers must be integers; got {number!r}")
        if number < 1 or number > page_count:
            raise ValueError(
                f"page number out of range: {number} (PDF has {page_count} pages)"
            )
    writer = PdfWriter()
    details: list[dict[str, Any]] = []
    for index in range(page_count):
        page = writer.add_page(reader.pages[index])
        number = index + 1
        before = (int(page.rotation or 0) % 360 + 360) % 360
        after = (
            (((before + rotation) % 360) + 360) % 360 if number in selected else before
        )
        if number in selected:
            page.rotation = after
        details.append({"page": number, "rotate_before": before, "rotate_after": after})
    with open(out_path, "wb") as handle:
        writer.write(handle)
    return details


async def rotate_pdf_bounded(
    pdf_path: str,
    out_path: str,
    pages: list[int],
    rotation: int,
) -> list[dict[str, Any]]:
    """rotate_pdf in a worker thread with a PDF_PARSE_TIMEOUT_S deadline.

    Keeps the event loop (and the activity heartbeats) responsive while an
    untrusted PDF is parsed and rewritten. Raises TimeoutError when the parse
    exceeds the deadline and ValueError from rotate_pdf (encrypted, over the
    cap, page out of range).

    Args:
        pdf_path (str): Local source PDF.
        out_path (str): Local output path to write.
        pages (list[int]): 1-based page numbers to rotate; empty means all pages.
        rotation (int): One of ROTATION_VALUES.

    Returns:
        list[dict[str, Any]]: The rotate_pdf result (per-page details).
    """
    return await asyncio.wait_for(
        asyncio.to_thread(rotate_pdf, pdf_path, out_path, pages, rotation),
        timeout=PDF_PARSE_TIMEOUT_S,
    )


# prompt for the name-independent front/back content check
FRONT_BACK_SYSTEM_PROMPT = (
    "You receive the OCR texts of two scans A and B that were scanned one after "
    "the other and have the same page count. Decide whether B contains the back "
    "sides of the same duplex document as A (front sides scanned as one stack in "
    "order, back sides as a second stack in reverse order). Typical cases: a "
    "letter whose back page carries only the remaining text and the signature, "
    "or an invoice whose last lines spilled onto the next page - the back can "
    "then look completely different from the front. Judge by content continuity "
    "(subject, sender, document number, letterhead), not by similar wording. "
    'Answer with JSON only: {"is_front_back": true/false, '
    '"confidence": 0.0 to 1.0, "reason": "short justification in the language of the document"}.'
)


@workflows.activity(
    name="front-back-check",
    start_to_close_timeout=timedelta(minutes=5),
    retry_policy_max_attempts=2,
)
async def front_back_check(
    front_text: str, back_text: str, model: str
) -> dict[str, Any]:
    """LLM check whether scan B holds the back sides of scan A.

    Activity front-back-check; judges by content continuity, not wording.

    Args:
        front_text (str): OCR text of the front scan (A).
        back_text (str): OCR text of the back scan (B).
        model (str): Mistral chat model.

    Returns:
        dict[str, Any]: Dict with is_front_back (bool), confidence (0.0-1.0, clamped) and
        reason (short justification); an unparseable answer yields
        is_front_back=False and confidence 0.0.
    """
    if TYPE_CHECKING:
        # Types only; the vendored semgrep import rules exempt function bodies.
        from mistralai.client.models import (
            AssistantMessage,
            ChatCompletionRequestMessageTypedDict,
        )

    client = get_mistral_client()
    messages: list[ChatCompletionRequestMessageTypedDict] = [
        {"role": "system", "content": FRONT_BACK_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Scan A text:\n{front_text[:TEXT_SNIPPET_CHARS]}\n\n"
                f"Scan B text:\n{back_text[:TEXT_SNIPPET_CHARS]}"
            ),
        },
    ]
    response = client.chat.complete(
        model=model,
        messages=messages,
        response_format={"type": "json_object"},
        temperature=0.0,
        top_p=1,
    )
    content = cast("AssistantMessage", response.choices[0].message).content
    try:
        data: Any = json.loads(content) if isinstance(content, str) else content
        is_front_back = bool(data.get("is_front_back"))
        confidence = float(data.get("confidence") or 0.0)
        reason = str(data.get("reason") or "")
    except (json.JSONDecodeError, TypeError, ValueError, AttributeError):
        is_front_back, confidence, reason = False, 0.0, ""
    return {
        "is_front_back": is_front_back,
        "confidence": max(0.0, min(1.0, confidence)),
        "reason": reason,
    }


# per-page text cap handed to the split planner (token budget per page)
SPLIT_TEXT_PER_PAGE = 1200
# prompt for LLM split planning (document-boundary heuristics inside)
SPLIT_SYSTEM_PROMPT = (
    "You receive the texts of all pages of a scanned PDF, each marked with "
    "'=== page N ==='. Check whether the PDF contains several independent "
    "documents (e.g. several letters or cover letters including attachments). "
    "Rules: "
    '1) "split_at" contains the page numbers AFTER which to split '
    "(ascending, no duplicates, between page 1 and the second-to-last page). "
    "If everything is exactly one coherent document, return an empty "
    "array []. "
    "2) Signals that a NEW document starts on a page (put that page number into "
    "split_at): "
    "(a) the date changes - a changed date is always a good indicator; "
    "(b) a page number changes, especially a running page number like "
    "'Seite 1 von 2' / 'Page 1 of 2' - a new 'x of y' run almost certainly "
    "means a new document; "
    "(c) a new company name / letterhead appears at the top of the page - if "
    "the company or contract partner changes, the document (e.g. an invoice) "
    "almost always changes there as well. "
    "Exception to (c): the other company may appear only because a third-party "
    "service was billed or passed through on someone else's behalf (e.g. "
    "'Fremdleistung im Namen von XY' / 'on behalf of XY') - that is NOT a new "
    "document. "
    "3) Verify every planned boundary before finalizing: if a boundary would cut "
    "through one coherent document, remove it (merge the affected parts back "
    "together) and re-plan - keep only boundaries you are sure about. "
    '4) "titles" contains one short, meaningful title per resulting part in the '
    "language of the document (max 80 characters; date, sender or subject if "
    'evident); the number of "titles" must match the number of parts '
    "(exactly one title when split_at is empty). "
    '5) "confidence" (0.0 to 1.0) rates how certain you are about the split '
    "points and titles. "
    "6) If the texts are ambiguous or a split point could fall in the middle of a "
    'document, set "needs_input": true and put a concrete, briefly answerable '
    'question in "question" (in the language of the document). '
    'Answer with JSON only: {"split_at": [n], "titles": ["..."], '
    '"confidence": 0.0, "needs_input": false, "question": ""}.'
)


def parse_split_plan(
    content: Any, page_count: int, fixed_split_at: list[int] | None = None
) -> dict[str, Any]:
    """Evaluates the model answer of the split-point/title planning.

    With fixed_split_at only titles are planned (the split points are fixed).
    Invalid proposals become a follow-up question (needs_input) instead of
    being passed on unchecked.

    Args:
        content (Any): Raw model answer (JSON string or already parsed dict).
        page_count (int): Total page count of the PDF.
        fixed_split_at (list[int] | None): Explicitly given split points, or None for full AI
            planning.

    Returns:
        dict[str, Any]: Dict with split_at (list of int), titles (list of str), confidence
        (0.0-1.0), needs_input (bool) and question (str).
    """

    def question(message: str) -> dict[str, Any]:
        """Build the needs-input question result.

        Args:
            message (str): The question to present.

        Returns:
            dict[str, Any]: The question result entry.
        """
        return {
            "split_at": [],
            "titles": [],
            "confidence": 0.0,
            "needs_input": True,
            "question": message,
        }

    data = content
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError:
            data = None
    if not isinstance(data, dict):
        return question("model response was not parseable JSON")
    try:
        confidence = float(data.get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    needs_input = bool(data.get("needs_input"))
    return_question = " ".join(str(data.get("question") or "").split())

    raw_cuts = fixed_split_at if fixed_split_at is not None else data.get("split_at")
    if raw_cuts in (None, [], ""):
        split_at: list[int] = []
        ranges: list[tuple[int, int]] = []
    else:
        if not isinstance(raw_cuts, (list, tuple)):
            return question("proposed split points are not a list")
        try:
            split_at = [int(cut) for cut in raw_cuts]
            ranges = part_ranges(page_count, split_at)
        except (TypeError, ValueError) as exc:
            return question(f"proposed split points invalid: {exc}")

    part_count = len(ranges) if ranges else 1
    titles: list[str] = []
    if isinstance(data.get("titles"), (list, tuple)):
        titles = [str(title).strip() for title in data["titles"] if str(title).strip()]
    if len(titles) != part_count:
        if fixed_split_at is None:
            needs_input = True
            return_question = (
                return_question
                or f"title count ({len(titles)}) does not match the number of parts ({part_count})"
            )
        titles = []
    return {
        "split_at": split_at,
        "titles": titles,
        "confidence": max(0.0, min(1.0, confidence)),
        "needs_input": needs_input,
        "question": return_question,
    }


@workflows.activity(
    name="plan-split",
    start_to_close_timeout=timedelta(minutes=5),
    retry_policy_max_attempts=2,
)
async def plan_split(
    page_texts: list[str],
    page_count: int,
    fixed_split_at: list[int] | None,
    model: str,
) -> dict[str, Any]:
    """Lets the LLM propose split points (activity plan-split).

    The prompt is only the fixed base prompt; the planned titles are discarded
    by the callers - part names are deterministic.

    Args:
        page_texts (list[str]): Per-page OCR texts; the list order is the 1-based page order.
        page_count (int): Total page count of the PDF.
        fixed_split_at (list[int] | None): Explicitly given split points; with None, split points
            are planned by the model.
        model (str): Mistral chat model.

    Returns:
        dict[str, Any]: The evaluated plan (see parse_split_plan).
    """
    if TYPE_CHECKING:
        # Types only; the vendored semgrep import rules exempt function bodies.
        from mistralai.client.models import (
            AssistantMessage,
            ChatCompletionRequestMessageTypedDict,
        )

    pages = "\n\n".join(
        f"=== page {number} ===\n{(text or '')[:SPLIT_TEXT_PER_PAGE]}"
        for number, text in enumerate(page_texts, start=1)
    )
    client = get_mistral_client()
    messages: list[ChatCompletionRequestMessageTypedDict] = [
        {"role": "system", "content": SPLIT_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Page count: {page_count}\n\nDocument texts:\n"
                f"{pages[:TEXT_SNIPPET_CHARS]}"
            ),
        },
    ]
    response = client.chat.complete(
        model=model,
        messages=messages,
        response_format={"type": "json_object"},
        temperature=0.0,
        top_p=1,
    )
    return parse_split_plan(
        cast("AssistantMessage", response.choices[0].message).content,
        page_count,
        fixed_split_at,
    )


def _page_confidence(text: str) -> float:
    """Confidence of a single page text, same weights as ocr_quality_metrics.

    Args:
        text (str): The text of one page.

    Returns:
        float: Confidence in [0, 1] for this page alone (rounded to 3 decimals).
    """
    stripped = (text or "").strip()
    empty_score = 0.0 if len(stripped) < OCR_EMPTY_PAGE_CHARS else 1.0
    non_space = [ch for ch in (text or "") if not ch.isspace()]
    alnum_ratio = (
        sum(1 for ch in non_space if ch.isalnum()) / len(non_space)
        if non_space
        else 0.0
    )
    words = [w for w in re.split(r"\s+", text or "") if w]
    vowels = set("aeiouyäöüAEIOUYÄÖÜ")
    if words:
        mean_len = sum(len(w) for w in words) / len(words)
        # real words: 2-15 chars and contain a vowel; OCR garbage is mostly
        # 1-char tokens or very long runs without vowels
        reasonable = sum(
            1 for w in words if 2 <= len(w) <= 15 and any(c in vowels for c in w)
        )
        word_score = reasonable / len(words)
    else:
        mean_len = 0.0
        word_score = 0.0
    # alnum ratio ~0.75+ is normal for real text; mean word length 3-9 typical
    alnum_score = min(1.0, alnum_ratio / 0.75)
    len_score = min(1.0, max(0.0, (12.0 - mean_len) / 9.0)) if mean_len else 0.0
    confidence = (
        0.30 * empty_score + 0.20 * alnum_score + 0.35 * word_score + 0.15 * len_score
    )
    return round(max(0.0, min(1.0, confidence)), 3)


def ocr_quality_metrics(pages: list[str]) -> dict[str, Any]:
    """Pure OCR-quality heuristic (no LLM, no vision).

    Signals: empty pages (below OCR_EMPTY_PAGE_CHARS non-space chars), the
    alphanumeric ratio of the non-space text, and the word-length distribution
    (real words are typically 2-15 chars with a vowel; OCR garbage is a pile of
    1-char or very long tokens). Weighted into a confidence in [0, 1]; the
    per-page confidences (page_confidences) drive the selective vision pass.

    Args:
        pages (list[str]): Per-page texts of the PDF.

    Returns:
        dict[str, Any]: Dict with confidence (0.0-1.0), low_confidence (confidence below
        OCR_QUALITY_MIN_CONFIDENCE), page_confidences (per-page confidence,
        list aligned with pages) and metrics (pages, empty_pages,
        alnum_ratio, mean_word_length, reasonable_word_ratio).
    """
    page_count = max(1, len(pages))
    empty_pages = sum(
        1 for page in pages if len((page or "").strip()) < OCR_EMPTY_PAGE_CHARS
    )
    text = " ".join(page or "" for page in pages)
    non_space = [ch for ch in text if not ch.isspace()]
    alnum_ratio = (
        sum(1 for ch in non_space if ch.isalnum()) / len(non_space)
        if non_space
        else 0.0
    )
    words = [w for w in re.split(r"\s+", text) if w]
    vowels = set("aeiouyäöüAEIOUYÄÖÜ")
    if words:
        mean_len = sum(len(w) for w in words) / len(words)
        # real words: 2-15 chars and contain a vowel; OCR garbage is mostly
        # 1-char tokens or very long runs without vowels
        reasonable = sum(
            1 for w in words if 2 <= len(w) <= 15 and any(c in vowels for c in w)
        )
        word_score = reasonable / len(words)
    else:
        mean_len = 0.0
        word_score = 0.0
    empty_score = 1.0 - (empty_pages / page_count)
    # alnum ratio ~0.75+ is normal for real text; mean word length 3-9 typical
    alnum_score = min(1.0, alnum_ratio / 0.75)
    len_score = min(1.0, max(0.0, (12.0 - mean_len) / 9.0)) if mean_len else 0.0
    confidence = round(
        0.30 * empty_score + 0.20 * alnum_score + 0.35 * word_score + 0.15 * len_score,
        3,
    )
    return {
        "confidence": max(0.0, min(1.0, confidence)),
        "low_confidence": confidence < OCR_QUALITY_MIN_CONFIDENCE,
        "page_confidences": [_page_confidence(page) for page in pages],
        "metrics": {
            "pages": page_count,
            "empty_pages": empty_pages,
            "alnum_ratio": round(alnum_ratio, 3),
            "mean_word_length": round(mean_len, 2),
            "reasonable_word_ratio": round(word_score, 3),
        },
    }


@workflows.activity(
    name="assess-ocr-quality",
    start_to_close_timeout=timedelta(minutes=2),
    retry_policy_max_attempts=2,
)
async def assess_ocr_quality(pages: list[str]) -> dict[str, Any]:
    """Activity wrapper around the pure ocr_quality_metrics heuristic.

    Args:
        pages (list[str]): Per-page texts of the PDF (or a single combined text).

    Returns:
        dict[str, Any]: The ocr_quality_metrics result: confidence, low_confidence, metrics.
    """
    return ocr_quality_metrics(pages)


# prompt for the vision OCR pass (reads page images, returns structured JSON per
# page: printed transcription in Markdown plus document type and non-printed
# elements such as handwriting, stamps, signatures and checkboxes; the Markdown
# transcription lands in the .md sidecar, tables as pipe tables)
VISION_OCR_SYSTEM_PROMPT = (
    "You receive the rendered page images of a scanned PDF (page numbers are "
    "given). For every page: classify the document type (letter, invoice, "
    "form, receipt, certificate, ...), list the notable non-printed elements "
    "(handwriting, stamps, signatures, checkboxes) with kind, position on the "
    "page and the content read verbatim, then transcribe the printed text "
    "exactly, in the language of the document, formatted as Markdown: "
    "tables as pipe-separated Markdown tables with a header separator row, "
    "lists as Markdown lists, headings as Markdown headings. Do not invent "
    'content; say "unreadable" instead of guessing. Do not normalize or '
    "complete numbers or names. Empty pages stay empty. Answer with JSON only: "
    '{"pages": {"<page number as string>": {"text": "<full Markdown transcription '
    'of the printed text>", "document_type": "<type>", "elements": [{"kind": '
    '"handwriting", "position": "top right", "content": "1234"}]}}}. '
    "A plain string as page value (transcription only) is also accepted."
)


def parse_vision_pages(data: Any) -> dict[str, dict[str, Any]]:
    """Normalizes the vision model's pages object into per-page detail dicts.

    Accepts both the old page value (plain string = transcription only) and
    the new object form (text / document_type / elements); malformed entries
    degrade to empty text instead of raising.

    Args:
        data (Any): The decoded "pages" value of the vision response
            (dict mapping page number string to str | dict), or anything else.

    Returns:
        dict[str, dict[str, Any]]: Dict mapping page number (str) to {"text": str, "document_type": str,
        "elements": list of {"kind": str, "position": str, "content": str}}.
    """
    pages: dict[str, dict[str, Any]] = {}
    if not isinstance(data, dict):
        return pages
    for key, value in data.items():
        page: dict[str, Any] = {"text": "", "document_type": "", "elements": []}
        if isinstance(value, str):
            page["text"] = value
        elif isinstance(value, dict):
            page["text"] = str(value.get("text") or "")
            page["document_type"] = str(value.get("document_type") or "")
            elements = value.get("elements")
            if isinstance(elements, list):
                page["elements"] = [
                    {
                        "kind": str(element.get("kind") or ""),
                        "position": str(element.get("position") or ""),
                        "content": str(element.get("content") or ""),
                    }
                    for element in elements
                    if isinstance(element, dict)
                ]
        pages[str(key)] = page
    return pages


@workflows.activity(
    name="vision-ocr-pass",
    start_to_close_timeout=timedelta(minutes=15),
    heartbeat_timeout=timedelta(minutes=2),
    retry_policy_max_attempts=2,
)
async def vision_ocr_pass(
    pdf_path: str, pages: list[int], model: str = ""
) -> dict[str, Any]:
    """Vision fallback: renders pages and reads them with a vision model.

    Renders the given pages of a local PDF (VISION_RENDER_DPI dpi, JPEG
    VISION_JPEG_QUALITY, longest edge capped at VISION_MAX_RENDER_PX) and reads
    them with a vision-capable chat model (base64 JPEG parts, at most
    VISION_MAX_IMAGES_PER_REQUEST images per request). Never writes anything -
    the caller stores the result (Markdown sidecar next to the PDF).

    Args:
        pdf_path (str): Local path of the PDF.
        pages (list[int]): 1-based page numbers to read; capped at MAX_VISION_PAGES.
        model (str): Vision model; empty selects the PDF_VISION_MODEL env knob.

    Returns:
        dict[str, Any]: Dict with pages_text (per-page transcription only), text (combined),
        model, confidence and low_confidence (quality of the vision text,
        threshold PDF_VISION_THRESHOLD), pages, plus document_type and elements
        (non-printed content such as handwriting/stamps with position, for the
        metadata flag and the run report only); on failure an additional error
        key.
    """
    if TYPE_CHECKING:
        # Types only; the vendored semgrep import rules exempt function bodies.
        from mistralai.client.models import (
            AssistantMessage,
            ChatCompletionRequestMessageTypedDict,
            ContentChunkTypedDict,
        )

    from worker.workflows.util.ocr import render_pdf_pages

    model = model or PDF_VISION_MODEL
    pages = [p for p in pages if p >= 1][:MAX_VISION_PAGES]
    if not pages:
        return {
            "pages_text": {},
            "text": "",
            "model": model,
            "confidence": 0.0,
            "error": "no pages",
        }
    renders = await asyncio.to_thread(
        render_pdf_pages,
        pdf_path,
        pages,
        VISION_MAX_RENDER_PX,
        dpi=VISION_RENDER_DPI,
        jpeg_quality=VISION_JPEG_QUALITY,
    )
    client = get_mistral_client()
    pages_text: dict[str, str] = {}
    page_details: dict[str, dict[str, Any]] = {}
    for start in range(0, len(pages), VISION_MAX_IMAGES_PER_REQUEST):
        batch = pages[start : start + VISION_MAX_IMAGES_PER_REQUEST]
        content: list[ContentChunkTypedDict] = [
            {
                "type": "text",
                "text": "Read these PDF pages. Page numbers: "
                + ", ".join(str(p) for p in batch),
            }
        ]
        for page in batch:
            image = renders.get(page)
            if image is None:
                continue
            content.append(
                {
                    "type": "image_url",
                    "image_url": "data:image/jpeg;base64,"
                    + base64.b64encode(image).decode("ascii"),
                }
            )
        messages: list[ChatCompletionRequestMessageTypedDict] = [
            {"role": "system", "content": VISION_OCR_SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ]
        response = client.chat.complete(
            model=model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=0.0,
            top_p=1,
        )
        message = cast("AssistantMessage", response.choices[0].message).content
        try:
            data: Any = json.loads(message) if isinstance(message, str) else message
            parsed = parse_vision_pages(
                data.get("pages") if isinstance(data, dict) else None
            )
            for key, detail in parsed.items():
                pages_text[key] = detail["text"]
                page_details[key] = detail
        except (json.JSONDecodeError, TypeError, ValueError, AttributeError):
            return {
                "pages_text": pages_text,
                "text": "",
                "model": model,
                "confidence": 0.0,
                "error": "vision model returned no JSON",
            }
    ordered = [pages_text.get(str(p), "") for p in pages]
    document_type = next(
        (
            page_details[str(p)]["document_type"]
            for p in pages
            if page_details.get(str(p), {}).get("document_type")
        ),
        "",
    )
    elements = [
        {"page": p, **element}
        for p in pages
        for element in page_details.get(str(p), {}).get("elements", [])
    ]
    quality = ocr_quality_metrics(ordered)
    return {
        "pages_text": {str(p): t for p, t in zip(pages, ordered, strict=True)},
        "text": "\n\n".join(ordered),
        "model": model,
        "confidence": quality["confidence"],
        "low_confidence": quality["low_confidence"]
        or quality["confidence"] < PDF_VISION_THRESHOLD,
        "pages": pages,
        "document_type": document_type,
        "elements": elements,
    }
