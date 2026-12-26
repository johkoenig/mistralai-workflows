# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Generic PDF OCR processor: one file, one folder or a folder tree.

target_path is either a single PDF file (extension .pdf, case
insensitive) or a folder. For a folder, all PDFs of the first level are
processed, with recursive=true also all subfolders.

Per file:

- PDF without a text layer -> OCR (Tesseract deu+eng, deskew, page rotation,
  see worker/ocr.py); the result replaces the file in Nextcloud.
- PDF with a text layer -> skipped; force=true forces reprocessing.
- keep_original (default false): the OCR result replaces the file in place;
  Nextcloud file versioning keeps the pre-OCR state. With keep_original=true
  the original is instead moved to <folder>/.originals/pdf-ocr/<name> before
  the replacement. If a backup already exists without a target file, a
  previously interrupted keep_original=true run is continued; if both exist,
  the file stays with an error message.
- In folder mode the .originals folder is never descended into, so backups
  are never reprocessed.
- In pipeline mode (with_pages_text=true) the existing text layer of skipped
  files is also quality-assessed (ocr_quality): a garbage text layer from an
  earlier bad OCR run is flagged low_confidence, so the vision fallback
  (pdf-vision) can handle the file (#44).

Only PDFs (case insensitive), no images. At most MAX_FILES_PER_RUN files are
processed per run; the rest is reported and skipped (please process large
batches locally).
apply_changes=false (dry run) executes OCR and checks fully,
but writes nothing back.

connector: name of the file connector from FILE_CONNECTORS_NEXTCLOUD_MCP (empty = default);
with several active Nextcloud connectors the caller selects the target connector.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import tempfile
from datetime import timedelta
from typing import Any

import pydantic
from mistralai import workflows
from mistralai.workflows.plugins.mistralai.connectors import (
    ConnectorClient,
    uses_connectors,
)

from worker.workflows.util.ocr import (
    OCR_LANGUAGES,
    read_text_info_bounded,
    run_ocrmypdf,
    run_with_heartbeat,
)
from worker.workflows.util.pdf_ops import (
    DEFAULT_FILE_CONNECTOR,
    FILE_CONNECTORS_NEXTCLOUD_MCP,
    MAX_CONCURRENT_OCR,
    SPLIT_TEXT_PER_PAGE,
    TEXT_SNIPPET_CHARS,
    assess_ocr_quality,
    ensure_folder,
    file_client,
    file_connectors,
    http_get,
    http_put,
    is_hidden_dir,
    list_names,
    listing_entries,
    nc_call,
    originals_dir,
    pick_url,
)

# per-run file limit for folder processing (rest is reported, not processed)
MAX_FILES_PER_RUN = 200
MAX_PAGES_TEXT = 100  # cap for the per-page text snippets (with_pages_text)
# activity heartbeat timeout: a lost task is noticed within ~2x this and retried
HEARTBEAT_TIMEOUT = timedelta(seconds=120)

logger = logging.getLogger("worker.pdf_ocr")


class PdfOcrInput(pydantic.BaseModel):
    """Start input of the pdf-ocr workflow.

    Attributes:
        target_path (str): Single PDF or folder to process.
        recursive (bool): Also process subfolders (folder mode).
        force (bool): Re-OCR even when a text layer is already present.
        keep_original (bool): Opt-in backup (default false): with true the
            original is moved to <folder>/.originals/pdf-ocr/<name> before
            replacement; with false the OCR result replaces the file in place
            (Nextcloud file versioning keeps the pre-OCR state). Resume of
            interrupted runs applies only with true.
        apply_changes (bool): False = dry run (report as planned, write
            nothing).
        languages (str): Tesseract language codes (default deu+eng).
        connector (str): File connector name (empty = default).
        with_pages_text (bool): When true, every result action also carries
            has_text, a text snippet and pages_text (per page, capped) so
            pipeline callers (pdf-scanner-processor) need no second download.
            Off by default to keep folder-run results small.
    """

    target_path: str
    recursive: bool = False
    force: bool = False
    keep_original: bool = False
    apply_changes: bool = True
    languages: str = OCR_LANGUAGES
    connector: str = ""
    with_pages_text: bool = False


def is_pdf_name(name: str) -> bool:
    """Checks whether a name ends in .pdf.

    Args:
        name (str): File name to check.

    Returns:
        bool: True when the name ends in .pdf (case insensitive).
    """
    return name.lower().endswith(".pdf")


def split_entries(
    folder: str, entries: list[Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Splits a folder listing into PDF files and subfolder paths.

    All dot-directories are skipped (.originals, .trashbin, ...): their
    contents are never reprocessed, even with recursive=true. A dot-directory
    passed explicitly as target_path is still processed.

    Args:
        folder (str): The folder the listing belongs to (paths are built from
            it).
        entries (list[Any]): Raw files_list entries.

    Returns:
        tuple[list[dict[str, Any]], list[str]]: Tuple (files, subfolders):
        files are dicts with name, path, size; subfolders are folder paths.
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
        elif is_pdf_name(name):
            files.append(
                {
                    "name": name,
                    "path": f"{folder}/{name}",
                    "size": int(entry.get("size") or 0),
                }
            )
    return files, subfolders


@workflows.activity(
    name="ocr-list-targets",
    start_to_close_timeout=timedelta(minutes=15),
    retry_policy_max_attempts=2,
)
async def list_targets(
    target_path: str, recursive: bool, connector: str = ""
) -> dict[str, Any]:
    """Lists a single file (extension .pdf) or a folder (contents) as targets.

    Args:
        target_path (str): File or folder path in Nextcloud.
        recursive (bool): Also descend into subfolders (folder mode).
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict with kind ("file" | "folder"), files (target
        dicts with name, path, size), total (all found PDFs) and truncated
        (True when more than MAX_FILES_PER_RUN were found; only the first
        MAX_FILES_PER_RUN are returned).
    """
    nc = file_client(connector)
    if is_pdf_name(target_path):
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
        current_files, subfolders = split_entries(current, listing_entries(result))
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


def _text_metadata(info: dict[str, Any], with_pages_text: bool) -> dict[str, Any]:
    """Builds the has_text + text snippet fields for a result action.

    Args:
        info (dict[str, Any]): read_text_info result (pages, page_count,
            has_text).
        with_pages_text (bool): Also include pages_text (per page, capped at
            SPLIT_TEXT_PER_PAGE, at most MAX_PAGES_TEXT pages).

    Returns:
        dict[str, Any]: Dict with has_text and text (capped at
        TEXT_SNIPPET_CHARS), plus pages_text when with_pages_text is true.
    """
    meta: dict[str, Any] = {
        "has_text": info["has_text"],
        "text": "\n".join(info["pages"])[:TEXT_SNIPPET_CHARS],
    }
    if with_pages_text:
        meta["pages_text"] = [
            (page or "")[:SPLIT_TEXT_PER_PAGE] for page in info["pages"]
        ][:MAX_PAGES_TEXT]
    return meta


async def _process_file_inner(
    entry: dict[str, Any],
    force: bool,
    keep_original: bool,
    apply_changes: bool,
    languages: str,
    nc: ConnectorClient,
    with_pages_text: bool = False,
) -> dict[str, Any]:
    """Loads a PDF, checks the text layer, OCRs it and writes it back.

    Args:
        entry (dict[str, Any]): File dict with name and path (as built by
            list_targets).
        force (bool): Re-OCR even with an existing text layer.
        keep_original (bool): Move the original to .originals/pdf-ocr/ before
            the replacement (enables resume of interrupted runs).
        apply_changes (bool): False = dry run (action "planned").
        languages (str): Tesseract language codes.
        nc (ConnectorClient): ConnectorClient of the file connector.
        with_pages_text (bool): Include per-page text snippets in the report.

    Returns:
        dict[str, Any]: The per-file report dict with path, pages, has_text,
        text and action (replaced | planned | skipped | error; "skipped" =
        text layer present and not force).
    """
    workdir = tempfile.mkdtemp(prefix="pdfocr-")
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

        info = await read_text_info_bounded(local)
        report: dict[str, Any] = {
            "path": entry["path"],
            "pages": info["page_count"],
            **_text_metadata(info, with_pages_text),
        }
        if info["has_text"] and not force:
            report["action"] = "skipped"
            report["reason"] = "text layer present"
            return report

        out_path = os.path.join(workdir, "ocr.pdf")
        run = await run_ocrmypdf(local, out_path, languages=languages, force=force)
        if not run["ok"]:
            report["action"] = "error"
            report["error"] = run["error"]
            return report
        new_info = await read_text_info_bounded(out_path)
        report["pages"] = new_info["page_count"]
        report.update(_text_metadata(new_info, with_pages_text))
        if not new_info["has_text"]:
            report["action"] = "error"
            report["error"] = "OCR ran through, but no text layer was produced"
            return report
        if not apply_changes:
            report["action"] = "planned"
            report["keep_original"] = keep_original
            return report

        size = os.path.getsize(out_path)
        if keep_original:
            parent = os.path.dirname(entry["path"])
            originals_root = originals_dir(parent, "pdf-ocr")
            orig_path = f"{originals_root}/{entry['name']}"
            await ensure_folder(nc, originals_root)
            if entry["name"] in await list_names(nc, originals_root):
                if entry["name"] in await list_names(nc, parent):
                    report["action"] = "error"
                    report["error"] = (
                        f"backup already exists: {orig_path} "
                        "(and target file as well); please clean up"
                    )
                    return report
                # Backup without target file: a previous run was interrupted
                # after the move; continue the upload now.
            else:
                await nc_call(
                    nc,
                    "files_move",
                    {
                        "from": entry["path"],
                        "to": orig_path,
                        "confirm": True,
                        "confirm_shared": True,
                    },
                )
            upload = await nc_call(
                nc,
                "files_upload",
                {
                    "path": entry["path"],
                    "size": size,
                    "confirm": True,
                    "confirm_shared": True,
                },
            )
            await run_with_heartbeat(
                http_put,
                pick_url(upload, "upload_url", "uploadUrl"),
                out_path,
                detail={"phase": "upload", "file": entry["name"]},
            )
            report["action"] = "replaced"
            report["original"] = orig_path
            return report

        replacement = await nc_call(
            nc,
            "files_checkout",
            {"path": entry["path"], "confirm": True, "confirm_shared": True},
        )
        await run_with_heartbeat(
            http_put,
            pick_url(replacement, "upload_url", "uploadUrl"),
            out_path,
            detail={"phase": "upload", "file": entry["name"]},
        )
        report["action"] = "replaced"
        return report
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@workflows.activity(
    name="ocr-process-file",
    start_to_close_timeout=timedelta(minutes=45),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def process_file(
    entry: dict[str, Any],
    force: bool,
    keep_original: bool,
    apply_changes: bool,
    languages: str,
    connector: str = "",
    with_pages_text: bool = False,
) -> dict[str, Any]:
    """Processes one PDF file completely (activity ocr-process-file).

    Log wrapper around _process_file_inner.

    Args:
        entry (dict[str, Any]): File dict with name and path (as built by
            list_targets).
        force (bool): Re-OCR even with an existing text layer.
        keep_original (bool): Archive the original under .originals/pdf-ocr/.
        apply_changes (bool): False = dry run.
        languages (str): Tesseract language codes.
        connector (str): File connector name (empty = default).
        with_pages_text (bool): Include per-page text snippets in the report.

    Returns:
        dict[str, Any]: The per-file report dict (see _process_file_inner).
    """
    nc = file_client(connector)
    logger.info(
        "processing %s (force=%s keep_original=%s apply=%s)",
        entry["path"],
        force,
        keep_original,
        apply_changes,
    )
    report = await _process_file_inner(
        entry, force, keep_original, apply_changes, languages, nc, with_pages_text
    )
    logger.info(
        "%s -> %s (%s)",
        entry["path"],
        report.get("action"),
        report.get("reason") or report.get("error") or "ok",
    )
    return report


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "PDF: OCR",
    "description": "Adds a searchable text layer to a single PDF or a folder via OCR (dry run supported, opt-in backups).",
}


@workflows.workflow.define(
    name="pdf-ocr",
    on_behalf_of=True,
    execution_timeout=timedelta(hours=3),
)
@uses_connectors(*file_connectors.values())
class PdfOcrWorkflow:
    """OCR processing of one file or a folder (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: PdfOcrInput) -> dict[str, Any]:
        """Collects the targets and processes them with bounded parallelism.

        Per file, a weak OCR result is additionally flagged via the
        assess-ocr-quality activity (ocr_quality in the action) so the orchestrator
        can route it through the vision fallback.

        Args:
            input (PdfOcrInput): The start input (target, switches, languages,
                connector).

        Returns:
            dict[str, Any]: The run report dict: target, kind (file | folder |
            error), applied, actions (per-file reports, including ocr_quality
            where assessed) and an optional note (e.g. truncation at
            MAX_FILES_PER_RUN).
        """
        connector = input.connector or DEFAULT_FILE_CONNECTOR
        if connector not in file_connectors:
            return {
                "target": input.target_path,
                "kind": "error",
                "applied": False,
                "actions": [],
                "error": (
                    f"unknown connector {input.connector!r}; available "
                    f"(FILE_CONNECTORS_NEXTCLOUD_MCP): {FILE_CONNECTORS_NEXTCLOUD_MCP}"
                ),
            }
        listing = await list_targets(input.target_path, input.recursive, connector)
        result: dict[str, Any] = {
            "target": input.target_path,
            "kind": listing["kind"],
            "applied": input.apply_changes,
            "actions": [],
        }
        if listing.get("truncated"):
            result["note"] = (
                f"{listing['total']} PDFs found, limit is {MAX_FILES_PER_RUN} "
                "per run; the rest was not processed (please start more "
                "targeted or process locally)"
            )
        files = listing["files"]
        if not files:
            result["note"] = "no PDFs found"
            return result

        semaphore = asyncio.Semaphore(MAX_CONCURRENT_OCR)

        async def handle(file: dict[str, Any]) -> dict[str, Any]:
            """OCR one file entry under the concurrency limit.

            Args:
                file (dict[str, Any]): The file entry to process.

            Returns:
                dict[str, Any]: The per-file OCR result.
            """
            async with semaphore:
                try:
                    report = await process_file(
                        file,
                        input.force,
                        input.keep_original,
                        input.apply_changes,
                        input.languages,
                        connector,
                        input.with_pages_text,
                    )
                    if report.get("has_text") and (
                        report.get("action") in ("replaced", "planned")
                        or (report.get("action") == "skipped" and input.with_pages_text)
                    ):
                        # Roadmap F (#34): flag weak OCR results as
                        # low_confidence. In pipeline mode (with_pages_text=true)
                        # skipped files (existing text layer) are assessed as
                        # well (#44), so the vision fallback also catches garbage
                        # text layers from earlier OCR runs.
                        report["ocr_quality"] = await assess_ocr_quality(
                            report.get("pages_text") or [report.get("text", "")]
                        )
                    return report
                # EG-COD-40 trust boundary: per-file isolation; one opaque failure must not abort the batch (issues #276, #299)
                except Exception as exc:  # noqa: BLE001
                    return {
                        "path": file["path"],
                        "action": "error",
                        "error": str(exc) or exc.__class__.__name__,
                    }

        result["actions"] = list(await asyncio.gather(*(handle(f) for f in files)))
        return result
