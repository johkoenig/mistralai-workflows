# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Compression of scanned PDFs with Ghostscript (pdf-compress).

target_path is either a single PDF file (extension .pdf, case insensitive)
or a folder; with recursive=true also all subfolders. In folder mode the
.originals folder is never descended into, so backups are never reprocessed.
At most MAX_FILES_PER_RUN files are processed per run (the rest is reported).

Per file the embedded images are recompressed with Ghostscript pdfwrite:
downsampling, JPEG quality and PNG quantization. Hard floor: no image is
ever downsampled below 300 dpi by any profile (owner decision 2026-11-30) -
Tesseract works at ~300 dpi, so every compressed PDF stays fully OCR- and
vision-capable. Profiles (archive default, web) differ only in quality above
that floor. The OCR text layer and the /VisionOcrPass metadata flag survive
(the flag is re-applied after gs, which may drop the /Info dict).

pdfa=true additionally converts to PDF/A-3 (separate flag, not a profile).
A failed conversion leaves the original untouched and is reported as error.

min_savings (default 0.2): the file is only replaced when the result is at
least 20% smaller; otherwise action "skipped" with both sizes.

keep_original (default false): the compressed file replaces the original in
place and the pre-compression state is covered by Nextcloud file versioning.
With keep_original=true the original is first moved to
<folder>/.originals/pdf-compress/<name> (opt-in, per the backup strategy in
ARCHITECTURE.md).

apply_changes=false (dry run) compresses fully and reports the plan
(action "planned" with sizes), but writes nothing back.

The workflow is started directly (Studio or chat) or called by
pdf-scanner-processor as a child workflow.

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
from mistralai.workflows.plugins.mistralai.connectors import uses_connectors

from worker.workflows.pdf.steps.pdf_ocr import MAX_FILES_PER_RUN, list_targets
from worker.workflows.util.compress import (
    DEFAULT_PROFILE,
    build_gs_command,
    looks_like_pdf,
    read_vision_flag,
    reapply_vision_flag,
    run_gs,
    should_replace,
)
from worker.workflows.util.ocr import read_text_info_bounded, run_with_heartbeat
from worker.workflows.util.pdf_ops import (
    DEFAULT_FILE_CONNECTOR,
    FILE_CONNECTORS_NEXTCLOUD_MCP,
    MAX_CONCURRENT_COMPRESS,
    ensure_folder,
    file_client,
    file_connectors,
    http_get,
    http_put,
    list_names,
    nc_call,
    originals_dir,
    pick_url,
    unique_filename,
)

logger = logging.getLogger("worker.pdf_compress")

# activity heartbeat timeout: a lost task is noticed within ~2x this and retried
HEARTBEAT_TIMEOUT = timedelta(seconds=120)


class PdfCompressInput(pydantic.BaseModel):
    """Start input of the pdf-compress workflow.

    Attributes:
        target_path (str): Single PDF or folder to compress.
        recursive (bool): Also process subfolders (folder mode).
        quality (str): Compression quality "archive" (default) or "web"; both
            enforce the 300 dpi downsampling floor and differ only above it.
        pdfa (bool): Additionally convert to PDF/A-3 (separate flag, not a
            profile).
        min_savings (float): Replace only when the result is at least this
            fraction smaller (default 0.2 = 20%).
        keep_original (bool): Opt-in backup (default false): true moves the
            original to .originals/pdf-compress/<name> before replacement;
            false replaces in place (Nextcloud file versioning keeps the
            pre-compression state).
        apply_changes (bool): False = dry run (report as planned, write
            nothing).
        connector (str): File connector name (empty = default).
    """

    target_path: str
    recursive: bool = False
    quality: str = pydantic.Field(
        default=DEFAULT_PROFILE,
        description=(
            'Compression quality: "archive" (default, high quality) or "web" '
            "(smaller). Both enforce the 300 dpi downsampling floor - quality "
            "levels differ only above it."
        ),
    )
    pdfa: bool = pydantic.Field(
        default=False,
        description=(
            "Additionally convert to PDF/A-3 (separate flag, not a profile); a "
            "failed conversion leaves the original untouched and is reported "
            "as error."
        ),
    )
    min_savings: float = pydantic.Field(
        default=0.2,
        description=(
            "Replace only when the result is at least this fraction smaller "
            "(default 0.2 = 20%); otherwise the file is reported as skipped "
            "with both sizes."
        ),
    )
    keep_original: bool = pydantic.Field(
        default=False,
        description=(
            "Opt-in backup (default false): with true the original is moved to "
            "<folder>/.originals/pdf-compress/<name> before replacement; with "
            "false the compressed file replaces the original in place "
            "(Nextcloud file versioning keeps the pre-compression state)."
        ),
    )
    apply_changes: bool = True
    connector: str = ""


async def _compress_file_inner(
    entry: dict[str, Any],
    quality: str,
    pdfa: bool,
    min_savings: float,
    keep_original: bool,
    apply_changes: bool,
    nc: Any,
) -> dict[str, Any]:
    """Downloads a PDF, compresses it with gs and writes it back (or plans).

    Args:
        entry (dict[str, Any]): File dict with name and path (as built by
            list_targets).
        quality (str): Compression quality key.
        pdfa (bool): PDF/A-3 switch.
        min_savings (float): Required savings fraction before replacing.
        keep_original (bool): Archive the original under
            .originals/pdf-compress/.
        apply_changes (bool): False = dry run.
        nc (Any): ConnectorClient of the file connector.

    Returns:
        dict[str, Any]: The per-file report dict with path, pages, has_text,
        size_before, size_after, saved_pct and action (replaced | planned |
        skipped | error).
    """
    workdir = tempfile.mkdtemp(prefix="pdfcompress-")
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

        # gs sniffs content by magic, not extension: never hand a non-PDF file to it
        if not looks_like_pdf(local):
            return {
                "path": entry["path"],
                "action": "error",
                "error": "input is not a PDF (header magic check failed); gs not invoked",
            }

        info = await read_text_info_bounded(local)
        vision_flag = read_vision_flag(local)
        size_before = os.path.getsize(local)
        report: dict[str, Any] = {
            "path": entry["path"],
            "pages": info["page_count"],
            "has_text": info["has_text"],
            "size_before": size_before,
            "quality": quality,
            "pdfa": pdfa,
        }

        out_path = os.path.join(workdir, "compressed.pdf")
        run = await run_gs(
            build_gs_command(quality, local, out_path, pdfa),
            out_path,
            base=entry["name"],
        )
        if not run["ok"]:
            # failed run (incl. PDF/A): the original is untouched, nothing uploaded
            report["action"] = "error"
            report["error"] = run["error"]
            return report
        if vision_flag is not None:
            # gs may drop the /Info dict - re-apply the vision flag
            flagged = os.path.join(workdir, "flagged.pdf")
            if reapply_vision_flag(local, out_path, flagged):
                out_path = flagged
        size_after = os.path.getsize(out_path)
        report["size_after"] = size_after
        report["saved_pct"] = (
            round(100.0 * (size_before - size_after) / size_before, 1)
            if size_before
            else 0.0
        )

        if not should_replace(size_before, size_after, min_savings):
            report["action"] = "skipped"
            report["reason"] = (
                f"savings {report['saved_pct']}% below min_savings {min_savings}"
            )
            return report
        if not apply_changes:
            report["action"] = "planned"
            report["keep_original"] = keep_original
            return report

        if keep_original:
            parent = entry["path"].rsplit("/", 1)[0] if "/" in entry["path"] else ""
            originals_root = originals_dir(parent, "pdf-compress")
            orig_path = f"{originals_root}/{unique_filename(entry['name'], await list_names(nc, originals_root))}"
            await ensure_folder(nc, originals_root)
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
                    "size": size_after,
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
    name="compress-process-file",
    start_to_close_timeout=timedelta(minutes=45),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def process_file(
    entry: dict[str, Any],
    quality: str,
    pdfa: bool,
    min_savings: float,
    keep_original: bool,
    apply_changes: bool,
    connector: str = "",
) -> dict[str, Any]:
    """Processes one PDF file completely (activity compress-process-file).

    Log wrapper around _compress_file_inner.

    Args:
        entry (dict[str, Any]): File dict with name and path (as built by
            list_targets).
        quality (str): Compression quality key.
        pdfa (bool): PDF/A-3 switch.
        min_savings (float): Required savings fraction before replacing.
        keep_original (bool): Archive the original under
            .originals/pdf-compress/.
        apply_changes (bool): False = dry run.
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: The per-file report dict (see _compress_file_inner).
    """
    nc = file_client(connector)
    logger.info(
        "compressing %s (quality=%s pdfa=%s keep_original=%s apply=%s)",
        entry["path"],
        quality,
        pdfa,
        keep_original,
        apply_changes,
    )
    report = await _compress_file_inner(
        entry, quality, pdfa, min_savings, keep_original, apply_changes, nc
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
    "display_name": "PDF: Compress",
    "description": "Downscales and compresses scanned PDFs with Ghostscript (archive/web profiles).",
}


@workflows.workflow.define(
    name="pdf-compress",
    on_behalf_of=True,
    execution_timeout=timedelta(hours=3),
)
@uses_connectors(*file_connectors.values())
class PdfCompressWorkflow:
    """Compression of one file or a folder (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: PdfCompressInput) -> dict[str, Any]:
        """Collects the targets and compresses them with bounded parallelism.

        Args:
            input (PdfCompressInput): The start input (target, quality,
                switches, connector).

        Returns:
            dict[str, Any]: The run report dict: target, kind (file | folder |
            error), applied, actions (per-file reports) and an optional note
            (e.g. truncation at MAX_FILES_PER_RUN).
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
        if input.quality not in ("archive", "web"):
            return {
                "target": input.target_path,
                "kind": "error",
                "applied": False,
                "actions": [],
                "error": f"unknown quality {input.quality!r}; available: archive, web",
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

        semaphore = asyncio.Semaphore(MAX_CONCURRENT_COMPRESS)

        async def handle(file: dict[str, Any]) -> dict[str, Any]:
            """Compress one file entry under the concurrency limit.

            Args:
                file (dict[str, Any]): The file entry to compress.

            Returns:
                dict[str, Any]: The per-file compression result.
            """
            async with semaphore:
                try:
                    return await process_file(
                        file,
                        input.quality,
                        input.pdfa,
                        input.min_savings,
                        input.keep_original,
                        input.apply_changes,
                        connector,
                    )
                # EG-COD-40 trust boundary: per-file isolation; one opaque failure must not abort the batch (issues #276, #299)
                except Exception as exc:  # noqa: BLE001
                    return {
                        "path": file["path"],
                        "action": "error",
                        "error": str(exc) or exc.__class__.__name__,
                    }

        result["actions"] = list(await asyncio.gather(*(handle(f) for f in files)))
        return result
