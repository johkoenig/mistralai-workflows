# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Shared machinery for the odf-*-to-pdf step workflows (text/spreadsheet/presentation).

All three converters (odf-text-to-pdf, odf-spreadsheet-to-pdf,
odf-presentation-to-pdf) differ only in the accepted ODF extensions; listing,
conversion and the run report are identical. The activities are registered once
here (odf-list-targets, odf-convert-file) and selected per workflow via the
`format` key of ODF_FORMATS.

Per file the document is downloaded, converted with
`soffice --headless --convert-to pdf` in a temp dir, and the resulting PDF is
uploaded next to the source as <stem>.pdf. The source file is read-only and is
never modified or deleted. Existing files are never overwritten: on a name
collision the target gets a counter suffix (_2, _3, ...).

apply_changes=false (dry run) converts fully and reports the plan
(action "planned" with the target name), but writes nothing back.

Fonts (#197): before conversion the font names requested by the document are
compared against the installed inventory (fc-list). All installed: convert as
authored. Missing and no substitute_missing_fonts map: the file fails with the
missing-font list and no PDF is produced. A given map is validated strictly
and applied by rewriting the downloaded working copy; the report then carries
the factual substitutions list. The workflow never substitutes on its own.

Glyphs (#214): after font resolution, every non-trivial character of the
document is checked for glyph coverage in its effective font (fc-list charset
query). A character without a glyph fails the file with the missing-glyph
list (character, codepoint, font) unless the caller passes a strictly
validated replace_missing_glyphs map, which is applied to the working copy
only; the report then carries the glyph_substitutions list.

Pages (#215): every successfully converted file reports its PDF page count as
`pages`. The optional input `expected_pages` (a single integer, or a
basename -> integer map in folder mode) asserts that count: on a mismatch the
file fails closed with `error_kind` `page_count_mismatch` (expected vs. actual)
and no PDF is written.

Converter purity (#216): the workflows are strict in/out converters. They
contain no hardcoded alias, replacement or fallback tables; every substitution
(font or glyph) takes effect only through the caller-provided input maps and
is fully reported. Any detected deviation from the source document's declared
properties (missing font, missing glyph, page-count mismatch) aborts the file
with an error instead of producing a best-effort PDF. The run report carries
an `errors` list aggregating all per-file deviations; an empty list means
every file converted faithfully.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import tempfile
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pydantic
from mistralai import workflows

from worker.workflows.util.convert import (
    build_soffice_command,
    is_odf_presentation_name,
    is_odf_spreadsheet_name,
    is_odf_text_name,
    looks_like_pdf,
    pdf_target_name,
    run_soffice,
)
from worker.workflows.util.fonts import (
    apply_font_substitutions,
    list_installed_fonts,
    requested_fonts_from_odf,
    validate_substitution_map,
)
from worker.workflows.util.glyphs import (
    apply_glyph_substitutions,
    families_covering_codepoint,
    find_missing_glyphs,
    validate_glyph_substitution_map,
)
from worker.workflows.util.ocr import run_with_heartbeat
from worker.workflows.util.pdf_ops import (
    DEFAULT_FILE_CONNECTOR,
    FILE_CONNECTORS_NEXTCLOUD_MCP,
    file_client,
    file_connectors,
    http_get,
    http_put,
    is_hidden_dir,
    list_names,
    listing_entries,
    nc_call,
    pdf_page_count_bounded,
    pick_url,
    unique_filename,
)

logger = logging.getLogger("worker.odf_convert_common")

MAX_FILES_PER_RUN = 200
MAX_CONCURRENT_CONVERT = int(os.environ.get("MAX_CONCURRENT_CONVERT", "2"))
# activity heartbeat timeout: a lost task is noticed within ~2x this and retried
HEARTBEAT_TIMEOUT = timedelta(seconds=120)

# ODF formats handled by the odf-*-to-pdf workflows, keyed by the `format` value
# the workflows pass to the shared activities: name predicate, human label and
# extension list for report notes.
ODF_FORMATS: dict[str, dict[str, Any]] = {
    "text": {
        "predicate": is_odf_text_name,
        "label": "ODF text",
        "extensions": ".odt/.ott",
    },
    "spreadsheet": {
        "predicate": is_odf_spreadsheet_name,
        "label": "ODF spreadsheet",
        "extensions": ".ods/.ots",
    },
    "presentation": {
        "predicate": is_odf_presentation_name,
        "label": "ODF presentation",
        "extensions": ".odp/.otp",
    },
}


class OdfConvertInput(pydantic.BaseModel):
    """Common start input of the odf-*-to-pdf workflows.

    Attributes:
        target_path (str): Single ODF file or a folder to convert.
        recursive (bool): Also process subfolders (folder mode).
        apply_changes (bool): False = dry run (report as planned, write nothing).
        connector (str): File connector name (empty = default).
        substitute_missing_fonts (dict[str, str]): Caller-ordered font substitution map
            (requested font -> replacement font); strictly validated and applied
            to a working copy only when fonts are missing (#197).
        replace_missing_glyphs (dict[str, str]): Caller-ordered glyph substitution map
            (character or U+XXXX codepoint -> replacement character or
            codepoint); strictly validated and applied to a working copy only
            when characters lack a glyph in their effective font (#214).
        expected_pages (int | dict[str, int] | None): Optional page-count assertion (#215): a single positive
            integer (applied to the target file, or to every file in folder
            mode) or a map of file basename -> positive integer (folder mode).
            On a mismatch the file fails closed with error_kind
            page_count_mismatch and no PDF is written.
    """

    target_path: str
    recursive: bool = False
    apply_changes: bool = True
    connector: str = ""
    substitute_missing_fonts: dict[str, str] = pydantic.Field(default_factory=dict)
    replace_missing_glyphs: dict[str, str] = pydantic.Field(default_factory=dict)
    expected_pages: int | dict[str, int] | None = None

    @pydantic.field_validator("expected_pages", mode="before")
    @classmethod
    def _validate_expected_pages(
        cls, value: int | dict[str, int] | None
    ) -> int | dict[str, int] | None:
        """Validates expected_pages strictly before coercion: positive integers only.

        Runs in before mode so that bools and numeric strings (which pydantic
        would otherwise coerce to int) are rejected instead of silently accepted.

        Args:
            value (int | dict[str, int] | None): The raw input value.

        Returns:
            int | dict[str, int] | None: The value unchanged when valid.

        Raises:
            ValueError: On a bool, a non-positive integer, a non-integer value,
                or a malformed map entry.
        """
        problem = expected_pages_problem(value)
        if problem:
            raise ValueError(problem)
        return value


def split_entries(
    folder: str, entries: list[Any], predicate: Callable[[str], bool]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Splits a folder listing into matching ODF files and subfolder paths.

    All dot-directories (.originals, .trashbin, ...) are skipped: their
    contents are never reprocessed, even with recursive=true.

    Args:
        folder (str): The folder the listing belongs to (paths are built from it).
        entries (list[Any]): Raw files_list entries.
        predicate (Callable[[str], bool]): Name check selecting the ODF variant (e.g. is_odf_text_name).

    Returns:
        tuple[list[dict[str, Any]], list[str]]: files are dicts with name, path, size;
        subfolders are folder paths.
    """
    files: list[dict[str, Any]] = []
    subfolders: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name") or ""
        if not name:
            continue
        if entry.get("isDir"):
            if not is_hidden_dir(name):
                subfolders.append(f"{folder}/{name}")
        elif predicate(name):
            files.append(
                {
                    "name": name,
                    "path": f"{folder}/{name}",
                    "size": int(entry.get("size") or 0),
                }
            )
    return files, subfolders


@workflows.activity(
    name="odf-list-targets",
    start_to_close_timeout=timedelta(minutes=10),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def list_targets(
    target_path: str, recursive: bool, connector: str = "", format: str = "text"
) -> dict[str, Any]:
    """Lists a single ODF file or a folder (contents) as conversion targets.

    Args:
        target_path (str): File or folder path in Nextcloud.
        recursive (bool): Also descend into subfolders (folder mode).
        connector (str): File connector name (empty = default).
        format (str): ODF variant key of ODF_FORMATS (text | spreadsheet | presentation).

    Returns:
        dict[str, Any]: Dict with kind ("file" | "folder"), files (target dicts with name,
        path, size), total (all found ODF files) and truncated (True when
        more than MAX_FILES_PER_RUN were found; only the first
        MAX_FILES_PER_RUN are returned).
    """
    predicate = ODF_FORMATS[format]["predicate"]
    nc = file_client(connector)
    if predicate(target_path):
        return {
            "kind": "file",
            "files": [
                {
                    "name": os.path.basename(target_path),
                    "path": target_path,
                    "size": 0,
                }
            ],
            "total": 1,
            "truncated": False,
        }

    folder = target_path.rstrip("/")
    files: list[dict[str, Any]] = []
    pending = [folder]
    while pending:
        current = pending.pop(0)
        result = await nc_call(nc, "files_list", {"path": current})
        current_files, subfolders = split_entries(
            current, listing_entries(result), predicate
        )
        files += current_files
        if recursive:
            pending += subfolders
    files.sort(key=lambda f: f["path"])
    total = len(files)
    return {
        "kind": "folder",
        "files": files[:MAX_FILES_PER_RUN],
        "total": total,
        "truncated": total > MAX_FILES_PER_RUN,
    }


def expected_pages_problem(value: Any) -> str | None:
    """Checks an expected_pages value for malformed shape; returns the problem message.

    Accepted: None, a positive int (not a bool), or a map of non-empty basename
    strings to positive ints (no bools, no numeric strings).

    Args:
        value (Any): The raw expected_pages value to check.

    Returns:
        str | None: None when the value is well-formed, otherwise a message describing the
        first problem found.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, dict)):
        return "expected_pages must be a positive integer or a basename -> integer map"
    if isinstance(value, int):
        if value < 1:
            return "expected_pages must be a positive integer (>= 1)"
        return None
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            return "expected_pages map keys must be non-empty file basenames"
        if isinstance(item, bool) or not isinstance(item, int) or item < 1:
            return f"expected_pages for {key!r} must be a positive integer (>= 1)"
    return None


def resolve_expected_pages(
    expected_pages: int | dict[str, int] | None, name: str
) -> tuple[int | None, str | None]:
    """Resolves the expected page count for one file from the expected_pages input.

    A single integer applies to the file directly (also in folder mode, where
    it then applies to every file); a basename -> integer map is looked up by
    the file's name. A map without an entry for the file means no assertion for
    that file.

    Args:
        expected_pages (int | dict[str, int] | None): The expected_pages input (None, positive int, or map).
        name (str): Basename of the file being converted.

    Returns:
        tuple[int | None, str | None]: expected is the asserted page count or None
        when the file has no assertion; error is a message when the input is
        malformed (never happens after OdfConvertInput validation, kept as a
        fail-closed guard).
    """
    problem = expected_pages_problem(expected_pages)
    if problem or expected_pages is None:
        return None, problem
    if isinstance(expected_pages, int):
        return expected_pages, None
    if name in expected_pages:
        return expected_pages[name], None
    return None, None


async def convert_file_inner(
    entry: dict[str, Any],
    apply_changes: bool,
    nc: Any,
    substitute_missing_fonts: dict[str, str] | None = None,
    replace_missing_glyphs: dict[str, str] | None = None,
    expected_pages: int | dict[str, int] | None = None,
) -> dict[str, Any]:
    """Downloads an ODF file, converts it to PDF and uploads the result (or plans).

    Before conversion the requested fonts of the document are checked against
    the installed inventory (#197): missing fonts without a substitution map
    fail the file with the missing-font list; a given map is strictly validated
    and applied to the downloaded working copy (the source is never modified).
    Then every non-trivial character is checked for glyph coverage in its
    effective font (#214): missing glyphs without a replace_missing_glyphs map
    fail the file with the missing-glyph list; a given map is strictly
    validated and applied to the working copy.

    After conversion the PDF page count is read (#215) and reported as `pages`;
    when `expected_pages` asserts a different count, the file fails closed with
    `error_kind` `page_count_mismatch` and no PDF is uploaded.

    Args:
        entry (dict[str, Any]): File dict with name and path (as built by list_targets).
        apply_changes (bool): False = dry run.
        nc (Any): ConnectorClient of the file connector.
        substitute_missing_fonts (dict[str, str] | None): Caller-ordered substitution map (requested ->
            replacement); empty = fail on missing fonts instead of substituting.
        replace_missing_glyphs (dict[str, str] | None): Caller-ordered glyph substitution map (character
            or codepoint -> replacement); empty = fail on missing glyphs.
        expected_pages (int | dict[str, int] | None): Optional page-count assertion (positive int, or basename ->
            int map); a mismatch fails the file closed (#215).

    Returns:
        dict[str, Any]: The per-file report dict with path, to, size and action
        (converted | planned | error). Successful runs carry substitutions
        ([{requested, replacement}], empty when nothing was substituted),
        glyph_substitutions (empty when nothing was replaced) and pages (the
        PDF page count); missing-font failures carry missing_fonts,
        missing-glyph failures carry missing_glyphs, page-count mismatches carry
        error_kind page_count_mismatch with expected_pages and pages. The
        source file is never modified.
    """
    workdir = tempfile.mkdtemp(prefix="odfconvert-")
    try:
        checkout = await nc_call(
            nc,
            "files_checkout",
            {"path": entry["path"], "confirm": True, "confirm_shared": True},
        )
        local = os.path.join(workdir, os.path.basename(entry["name"]))
        await run_with_heartbeat(
            http_get,
            pick_url(checkout, "download_url", "downloadUrl"),
            local,
            detail={"phase": "download", "file": entry["name"]},
        )

        mapping = substitute_missing_fonts or {}
        requested = requested_fonts_from_odf(local)
        installed = list_installed_fonts()
        missing = sorted(requested - installed)
        report: dict[str, Any] = {"path": entry["path"], "size": entry.get("size", 0)}
        if missing and not mapping:
            report["action"] = "error"
            report["error"] = (
                "missing fonts (not installed in the worker image): "
                + ", ".join(missing)
            )
            report["missing_fonts"] = missing
            return report
        if mapping:
            errors = validate_substitution_map(mapping, requested, installed)
            if errors:
                report["action"] = "error"
                report["error"] = "invalid substitute_missing_fonts: " + "; ".join(
                    errors
                )
                return report
        substitutions: list[dict[str, str]] = []
        if mapping:
            substitutions = apply_font_substitutions(local, mapping)
        report["substitutions"] = substitutions

        glyph_map = replace_missing_glyphs or {}
        missing_glyphs = find_missing_glyphs(local, families_covering_codepoint)
        if missing_glyphs and not glyph_map:
            report["action"] = "error"
            report["error"] = (
                "missing glyphs (no glyph in the effective font): "
                + "; ".join(
                    f"{entry_glyph['codepoint']} ({entry_glyph['character']!r}) "
                    f"in {entry_glyph['font']}"
                    for entry_glyph in missing_glyphs
                )
            )
            report["missing_glyphs"] = missing_glyphs
            return report
        glyph_substitutions: list[dict[str, str]] = []
        if glyph_map:
            glyph_errors = validate_glyph_substitution_map(
                glyph_map, missing_glyphs, families_covering_codepoint
            )
            if glyph_errors:
                report["action"] = "error"
                report["error"] = "invalid replace_missing_glyphs: " + "; ".join(
                    glyph_errors
                )
                return report
            if missing_glyphs:
                glyph_substitutions = apply_glyph_substitutions(local, glyph_map)
        report["glyph_substitutions"] = glyph_substitutions

        out_dir = os.path.join(workdir, "out")
        os.mkdir(out_dir)
        out_path = os.path.join(
            out_dir, pdf_target_name(os.path.basename(entry["name"]))
        )
        run = await run_soffice(
            build_soffice_command(local, out_dir), out_path, base=entry["name"]
        )
        if not run["ok"] or not looks_like_pdf(out_path):
            report["action"] = "error"
            report["error"] = (
                run["error"] or "conversion produced no PDF (header magic check failed)"
            )
            return report

        try:
            pages = await pdf_page_count_bounded(out_path)
        except (ValueError, TimeoutError) as exc:
            report["action"] = "error"
            report["error"] = f"converted PDF page count unreadable: {exc}"
            return report
        report["pages"] = pages
        expected, expected_error = resolve_expected_pages(expected_pages, entry["name"])
        if expected_error:
            report["action"] = "error"
            report["error"] = f"invalid expected_pages: {expected_error}"
            return report
        if expected is not None and pages != expected:
            report["action"] = "error"
            report["error_kind"] = "page_count_mismatch"
            report["expected_pages"] = expected
            report["error"] = (
                f"page_count_mismatch: expected {expected} page(s), "
                f"conversion produced {pages}"
            )
            return report

        parent = entry["path"].rsplit("/", 1)[0] if "/" in entry["path"] else ""
        target_name = unique_filename(
            pdf_target_name(entry["name"]), await list_names(nc, parent)
        )
        target = f"{parent}/{target_name}" if parent else target_name
        report["output"] = target
        report["size_after"] = os.path.getsize(out_path)
        if not apply_changes:
            report["action"] = "planned"
            return report

        upload = await nc_call(
            nc,
            "files_upload",
            {
                "path": target,
                "size": report["size_after"],
                "confirm": True,
                "confirm_shared": True,
            },
        )
        await run_with_heartbeat(
            http_put,
            pick_url(upload, "upload_url", "uploadUrl"),
            out_path,
            detail={"phase": "upload", "file": target_name},
        )
        report["action"] = "converted"
        return report
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@workflows.activity(
    name="odf-convert-file",
    start_to_close_timeout=timedelta(minutes=45),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def convert_file(
    entry: dict[str, Any],
    apply_changes: bool,
    connector: str = "",
    substitute_missing_fonts: dict[str, str] | None = None,
    replace_missing_glyphs: dict[str, str] | None = None,
    expected_pages: int | dict[str, int] | None = None,
) -> dict[str, Any]:
    """Converts one ODF file completely (activity odf-convert-file).

    Log wrapper around convert_file_inner.

    Args:
        entry (dict[str, Any]): File dict with name and path (as built by list_targets).
        apply_changes (bool): False = dry run.
        connector (str): File connector name (empty = default).
        substitute_missing_fonts (dict[str, str] | None): Caller-ordered font substitution map (#197).
        replace_missing_glyphs (dict[str, str] | None): Caller-ordered glyph substitution map (#214).
        expected_pages (int | dict[str, int] | None): Optional page-count assertion (#215).

    Returns:
        dict[str, Any]: The per-file report dict (see convert_file_inner).
    """
    nc = file_client(connector)
    logger.info("converting %s (apply=%s)", entry["path"], apply_changes)
    report = await convert_file_inner(
        entry,
        apply_changes,
        nc,
        substitute_missing_fonts,
        replace_missing_glyphs,
        expected_pages,
    )
    logger.info(
        "%s -> %s (%s)",
        entry["path"],
        report.get("action"),
        report.get("output") or report.get("error") or "ok",
    )
    return report


async def run_conversion(
    target_path: str,
    recursive: bool,
    apply_changes: bool,
    connector: str,
    format: str,
    substitute_missing_fonts: dict[str, str] | None = None,
    replace_missing_glyphs: dict[str, str] | None = None,
    expected_pages: int | dict[str, int] | None = None,
) -> dict[str, Any]:
    """Entrypoint body shared by all odf-*-to-pdf workflows.

    Collects the targets of the given ODF variant and converts them with
    bounded parallelism.

    Args:
        target_path (str): File or folder path in Nextcloud.
        recursive (bool): Also process subfolders (folder mode).
        apply_changes (bool): False = dry run.
        connector (str): File connector name (empty = default).
        format (str): ODF variant key of ODF_FORMATS (text | spreadsheet | presentation).
        substitute_missing_fonts (dict[str, str] | None): Caller-ordered font substitution map (#197).
        replace_missing_glyphs (dict[str, str] | None): Caller-ordered glyph substitution map (#214).
        expected_pages (int | dict[str, int] | None): Optional page-count assertion, positive int or
            basename -> int map (#215); map keys must be basenames of the
            targets of this run.

    Returns:
        dict[str, Any]: The run report dict: target, kind (file | folder | error), applied,
        actions (per-file reports), errors (the per-file deviations, empty when
        every file converted faithfully, #216) and an optional note (e.g.
        truncation at MAX_FILES_PER_RUN).
    """
    spec = ODF_FORMATS[format]
    connector = connector or DEFAULT_FILE_CONNECTOR
    if connector not in file_connectors:
        return {
            "target": target_path,
            "kind": "error",
            "applied": False,
            "actions": [],
            "errors": [],
            "error": (
                f"unknown connector {connector!r}; available "
                f"(FILE_CONNECTORS_NEXTCLOUD_MCP): {FILE_CONNECTORS_NEXTCLOUD_MCP}"
            ),
        }
    listing = await list_targets(target_path, recursive, connector, format)
    result: dict[str, Any] = {
        "target": target_path,
        "kind": listing["kind"],
        "applied": apply_changes,
        "actions": [],
        "errors": [],
    }
    if listing.get("truncated"):
        result["note"] = (
            f"{listing['total']} {spec['label']} files found, limit is "
            f"{MAX_FILES_PER_RUN} per run; the rest was not processed"
        )
    files = listing["files"]
    if not files:
        result["note"] = f"no {spec['label']} files ({spec['extensions']}) found"
        result["errors"] = []
        return result
    if isinstance(expected_pages, dict):
        known = {f["name"] for f in files}
        unknown = sorted(set(expected_pages) - known)
        if unknown:
            return {
                "target": target_path,
                "kind": "error",
                "applied": False,
                "actions": [],
                "errors": [],
                "error": (
                    "invalid expected_pages: no target file named "
                    + ", ".join(repr(name) for name in unknown)
                ),
            }

    semaphore = asyncio.Semaphore(MAX_CONCURRENT_CONVERT)

    async def handle(file: dict[str, Any]) -> dict[str, Any]:
        """Convert one file entry under the concurrency limit.

        Args:
            file (dict[str, Any]): The file entry to convert.

        Returns:
            dict[str, Any]: The per-file conversion result.
        """
        async with semaphore:
            try:
                return await convert_file(
                    file,
                    apply_changes,
                    connector,
                    substitute_missing_fonts,
                    replace_missing_glyphs,
                    expected_pages,
                )
            # EG-COD-40 trust boundary: per-file isolation; one opaque failure must not abort the batch (issues #276, #299)
            except Exception as exc:  # noqa: BLE001
                return {
                    "path": file["path"],
                    "action": "error",
                    "error": str(exc) or exc.__class__.__name__,
                }

    result["actions"] = list(await asyncio.gather(*(handle(f) for f in files)))
    result["errors"] = [
        dict(action) for action in result["actions"] if action.get("action") == "error"
    ]
    return result
