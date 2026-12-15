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
        target_path: Single ODF file or a folder to convert.
        recursive: Also process subfolders (folder mode).
        apply_changes: False = dry run (report as planned, write nothing).
        connector: File connector name (empty = default).
        substitute_missing_fonts: Caller-ordered font substitution map
            (requested font -> replacement font); strictly validated and applied
            to a working copy only when fonts are missing (#197).
        replace_missing_glyphs: Caller-ordered glyph substitution map
            (character or U+XXXX codepoint -> replacement character or
            codepoint); strictly validated and applied to a working copy only
            when characters lack a glyph in their effective font (#214).
    """

    target_path: str
    recursive: bool = False
    apply_changes: bool = True
    connector: str = ""
    substitute_missing_fonts: dict[str, str] = pydantic.Field(default_factory=dict)
    replace_missing_glyphs: dict[str, str] = pydantic.Field(default_factory=dict)


def split_entries(
    folder: str, entries: list[Any], predicate: Callable[[str], bool]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Splits a folder listing into matching ODF files and subfolder paths.

    All dot-directories (.originals, .trashbin, ...) are skipped: their
    contents are never reprocessed, even with recursive=true.

    Args:
        folder: The folder the listing belongs to (paths are built from it).
        entries: Raw files_list entries.
        predicate: Name check selecting the ODF variant (e.g. is_odf_text_name).

    Returns:
        Tuple (files, subfolders): files are dicts with name, path, size;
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
        target_path: File or folder path in Nextcloud.
        recursive: Also descend into subfolders (folder mode).
        connector: File connector name (empty = default).
        format: ODF variant key of ODF_FORMATS (text | spreadsheet | presentation).

    Returns:
        Dict with kind ("file" | "folder"), files (target dicts with name,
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


async def convert_file_inner(
    entry: dict[str, Any],
    apply_changes: bool,
    nc: Any,
    substitute_missing_fonts: dict[str, str] | None = None,
    replace_missing_glyphs: dict[str, str] | None = None,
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

    Args:
        entry: File dict with name and path (as built by list_targets).
        apply_changes: False = dry run.
        nc: ConnectorClient of the file connector.
        substitute_missing_fonts: Caller-ordered substitution map (requested ->
            replacement); empty = fail on missing fonts instead of substituting.
        replace_missing_glyphs: Caller-ordered glyph substitution map (character
            or codepoint -> replacement); empty = fail on missing glyphs.

    Returns:
        The per-file report dict with path, to, size and action
        (converted | planned | error). Successful runs carry substitutions
        ([{requested, replacement}], empty when nothing was substituted) and
        glyph_substitutions (empty when nothing was replaced); missing-font
        failures carry missing_fonts, missing-glyph failures carry
        missing_glyphs. The source file is never modified.
    """
    workdir = tempfile.mkdtemp(prefix="odfconvert-")
    try:
        checkout = await nc_call(
            nc,
            "files_checkout",
            {"path": entry["path"], "confirm": True, "confirm_shared": True},
        )
        local = os.path.join(workdir, entry["name"])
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
        out_path = os.path.join(out_dir, pdf_target_name(entry["name"]))
        run = await run_soffice(
            build_soffice_command(local, out_dir), out_path, base=entry["name"]
        )
        if not run["ok"] or not looks_like_pdf(out_path):
            report["action"] = "error"
            report["error"] = (
                run["error"] or "conversion produced no PDF (header magic check failed)"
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
) -> dict[str, Any]:
    """Converts one ODF file completely (activity odf-convert-file).

    Log wrapper around convert_file_inner.

    Args:
        entry: File dict with name and path (as built by list_targets).
        apply_changes: False = dry run.
        connector: File connector name (empty = default).
        substitute_missing_fonts: Caller-ordered font substitution map (#197).
        replace_missing_glyphs: Caller-ordered glyph substitution map (#214).

    Returns:
        The per-file report dict (see convert_file_inner).
    """
    nc = file_client(connector)
    logger.info("converting %s (apply=%s)", entry["path"], apply_changes)
    report = await convert_file_inner(
        entry, apply_changes, nc, substitute_missing_fonts, replace_missing_glyphs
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
) -> dict[str, Any]:
    """Entrypoint body shared by all odf-*-to-pdf workflows.

    Collects the targets of the given ODF variant and converts them with
    bounded parallelism.

    Args:
        target_path: File or folder path in Nextcloud.
        recursive: Also process subfolders (folder mode).
        apply_changes: False = dry run.
        connector: File connector name (empty = default).
        format: ODF variant key of ODF_FORMATS (text | spreadsheet | presentation).
        substitute_missing_fonts: Caller-ordered font substitution map (#197).
        replace_missing_glyphs: Caller-ordered glyph substitution map (#214).

    Returns:
        The run report dict: target, kind (file | folder | error), applied,
        actions (per-file reports) and an optional note (e.g. truncation at
        MAX_FILES_PER_RUN).
    """
    spec = ODF_FORMATS[format]
    connector = connector or DEFAULT_FILE_CONNECTOR
    if connector not in file_connectors:
        return {
            "target": target_path,
            "kind": "error",
            "applied": False,
            "actions": [],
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
    }
    if listing.get("truncated"):
        result["note"] = (
            f"{listing['total']} {spec['label']} files found, limit is "
            f"{MAX_FILES_PER_RUN} per run; the rest was not processed"
        )
    files = listing["files"]
    if not files:
        result["note"] = f"no {spec['label']} files ({spec['extensions']}) found"
        return result

    semaphore = asyncio.Semaphore(MAX_CONCURRENT_CONVERT)

    async def handle(file: dict[str, Any]) -> dict[str, Any]:
        async with semaphore:
            try:
                return await convert_file(
                    file,
                    apply_changes,
                    connector,
                    substitute_missing_fonts,
                    replace_missing_glyphs,
                )
            except Exception as exc:
                return {
                    "path": file["path"],
                    "action": "error",
                    "error": str(exc) or exc.__class__.__name__,
                }

    result["actions"] = list(await asyncio.gather(*(handle(f) for f in files)))
    return result
