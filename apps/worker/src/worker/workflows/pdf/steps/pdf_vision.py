"""Vision OCR fallback step (pdf-vision) - roadmap point G.

Renders pages of a scanned PDF (300 dpi JPEG by default, see
vision-ocr-pass in pdf_ops.py) and reads them with a vision-capable chat
model (base64 JPEG parts). Besides the printed transcription the model also
reports the document type and non-printed elements (handwriting, stamps,
signatures, checkboxes with position and verbatim content); those go into the
/VisionOcrPass metadata flag and the run report only. The vision text feeds
duplex detection, split planning and naming in the orchestrator - it never
replaces the PDF's searchable text layer (that stays Tesseract's job; chat
vision returns no coordinates, so no vision-based text layer, non-goal).

Standalone use: target_path (single PDF or folder), optional explicit pages,
force, apply_changes (dry run plans everything and writes nothing), model
(empty = PDF_VISION_MODEL env, default mistral-small-latest).

Result storage (apply_changes=true): a sidecar <name>.txt next to the PDF
plus a processing flag in the PDF metadata (model, confidence, date, pages,
document_type, elements). Never overwrites: sidecar name collisions get _2,
_3, ... suffixes. The original PDF is only rewritten to add the metadata flag.

Without explicit pages, the vision pass is selective per page: only pages
whose per-page OCR confidence is below OCR_QUALITY_MIN_CONFIDENCE are
rendered (files without any text layer and force=true read all pages);
page count per file is capped by MAX_VISION_PAGES.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
from datetime import datetime, timedelta
from typing import Any

import pydantic
from mistralai import workflows
from mistralai.workflows.plugins.mistralai.connectors import (
    uses_connectors,
)

from worker.workflows.pdf.steps.pdf_ocr import list_targets
from worker.workflows.util.ocr import (
    OCR_LANGUAGES,
    read_text_info_bounded,
    run_with_heartbeat,
)
from worker.workflows.util.pdf_ops import (
    MAX_CONCURRENT_OCR,
    file_client,
    file_connectors,
    http_get,
    http_put,
    list_names,
    nc_call,
    ocr_quality_metrics,
    pick_url,
    select_vision_pages,
    unique_filename,
    vision_ocr_pass,
)

# activity heartbeat timeout: a lost task is noticed within ~2x this and retried
HEARTBEAT_TIMEOUT = timedelta(seconds=120)

logger = logging.getLogger("worker.pdf_vision")


class PdfVisionInput(pydantic.BaseModel):
    """Start input of the pdf-vision workflow.

    Attributes:
        target_path: Single PDF or folder to process.
        recursive: Also process subfolders (folder mode).
        pages: Explicit 1-based page numbers to read; None = decide per file.
        force: Read all pages even when the OCR quality looks ok.
        apply_changes: False = dry run (report as planned, write nothing).
        model: Vision model override (empty = PDF_VISION_MODEL env knob).
        languages: Interface compatibility with pdf-ocr; the vision model reads
            the document language itself.
        connector: File connector name (empty = default).
    """

    target_path: str
    recursive: bool = False
    pages: list[int] | None = None
    force: bool = False
    apply_changes: bool = True
    model: str = ""  # empty -> PDF_VISION_MODEL env knob
    languages: str = OCR_LANGUAGES  # interface compatibility; vision reads the document language itself
    connector: str = ""


@workflows.activity(
    name="vision-load-file",
    start_to_close_timeout=timedelta(minutes=10),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def vision_load_file(
    entry: dict[str, Any],
    pages: list[int] | None,
    force: bool,
    connector: str = "",
) -> dict[str, Any]:
    """Downloads one PDF and decides which pages to vision-read.

    Explicit pages win; otherwise force=true or a file without any text layer
    reads all pages, and without force only pages whose per-page OCR
    confidence is below the quality threshold are selected (pages with good
    OCR are not rendered).

    Args:
        entry: File dict with name and path (as built by list_targets).
        pages: Explicit 1-based page numbers, or None.
        force: Read all pages regardless of the OCR quality.
        connector: File connector name (empty = default).

    Returns:
        Dict with action ("vision_pass" | "skipped"), path, name, local_path,
        workdir, page_count, has_text, render_pages and ocr_quality; "skipped"
        carries only path, action, reason and ocr_quality.
    """
    nc = file_client(connector)
    workdir = tempfile.mkdtemp(prefix="pdfvision-")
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
        quality = ocr_quality_metrics(info["pages"])
        render_pages = select_vision_pages(
            quality["page_confidences"],
            info["page_count"],
            pages,
            force,
            info["has_text"],
        )
        if render_pages is None:
            shutil.rmtree(workdir, ignore_errors=True)
            return {
                "path": entry["path"],
                "action": "skipped",
                "reason": "OCR quality ok",
                "ocr_quality": quality,
            }
        action = "vision_pass"
        return {
            "path": entry["path"],
            "name": entry["name"],
            "action": action,
            "local_path": local,
            "workdir": workdir,
            "page_count": info["page_count"],
            "has_text": info["has_text"],
            "render_pages": render_pages,
            "ocr_quality": quality,
        }
    except Exception:
        shutil.rmtree(workdir, ignore_errors=True)
        raise


@workflows.activity(
    name="vision-store-result",
    start_to_close_timeout=timedelta(minutes=10),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def vision_store_result(
    entry: dict[str, Any],
    workdir: str,
    local_path: str,
    vision: dict[str, Any],
    apply_changes: bool,
    connector: str = "",
) -> dict[str, Any]:
    """Stores a vision result: sidecar plus PDF metadata flag.

    With apply_changes=true a sidecar <name>.txt is written next to the PDF
    and a processing flag (model, confidence, date, pages, document_type,
    elements) is set in the PDF metadata; the searchable text layer is never
    replaced. With apply_changes=false (dry run) only the plan is reported.
    Cleans up the workdir.

    Args:
        entry: The loaded file dict (from vision_load_file).
        workdir: Temp dir of the loaded file (removed afterwards).
        local_path: Local path of the downloaded PDF.
        vision: The vision_ocr_pass result.
        apply_changes: False = dry run.
        connector: File connector name (empty = default).

    Returns:
        The report dict with path, action (vision_pass | planned), pages, model,
        confidence, low_confidence, text, sidecar, document_type, elements and
        metadata_flag.
    """
    nc = file_client(connector)
    try:
        folder = os.path.dirname(entry["path"])
        stem = entry["name"].rsplit(".", 1)[0]
        sidecar = f"{folder}/{stem}.txt"
        report: dict[str, Any] = {
            "path": entry["path"],
            "action": "planned" if not apply_changes else "vision_pass",
            "pages": vision.get("pages", []),
            "model": vision.get("model"),
            "confidence": vision.get("confidence"),
            "low_confidence": vision.get("low_confidence"),
            "text": vision.get("text", ""),
            "document_type": vision.get("document_type", ""),
            "elements": vision.get("elements", []),
            "sidecar": sidecar,
        }
        if not apply_changes:
            return report
        taken = await list_names(nc, folder)
        sidecar = f"{folder}/{unique_filename(os.path.basename(sidecar), taken)}"
        await nc_call(
            nc,
            "files_create",
            {
                "path": sidecar,
                "content": vision.get("text", ""),
                "confirm": True,
                "confirm_shared": True,
            },
        )
        report["sidecar"] = sidecar
        # Processing flag in the PDF metadata (model, confidence, date, pages,
        # document_type, elements); the searchable text layer is untouched.
        flag = {
            "model": vision.get("model"),
            "confidence": vision.get("confidence"),
            "date": datetime.now().astimezone().isoformat(timespec="seconds"),
            "pages": vision.get("pages", []),
            "document_type": vision.get("document_type", ""),
            "elements": vision.get("elements", []),
        }
        out_path = os.path.join(workdir, "flagged.pdf")
        await asyncio.to_thread(_write_metadata_flag, local_path, out_path, flag)
        checkout = await nc_call(
            nc,
            "files_checkout",
            {"path": entry["path"], "confirm": True, "confirm_shared": True},
        )
        await run_with_heartbeat(
            http_put,
            pick_url(checkout, "upload_url", "uploadUrl"),
            out_path,
            detail={"phase": "upload", "file": entry["name"]},
        )
        report["metadata_flag"] = flag
        return report
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _write_metadata_flag(pdf_path: str, out_path: str, flag: dict[str, Any]) -> None:
    """Writes the /VisionOcrPass processing flag into a copy of the PDF.

    Args:
        pdf_path: Local source PDF (not modified).
        out_path: Local output path for the flagged copy.
        flag: The flag value (serialized as JSON into the PDF docinfo).

    Returns:
        None; the flagged PDF is written to out_path.
    """
    import pikepdf

    with pikepdf.open(pdf_path) as pdf:
        pdf.docinfo["/VisionOcrPass"] = json.dumps(flag, ensure_ascii=False)
        pdf.save(out_path)


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "PDF: Vision OCR",
    "description": "Vision fallback for scanned PDFs: renders pages and reads them with a vision model.",
}


@workflows.workflow.define(
    name="pdf-vision",
    on_behalf_of=True,
    execution_timeout=timedelta(hours=3),
)
@uses_connectors(*file_connectors.values())
class PdfVisionWorkflow:
    """Vision OCR fallback: renders flagged pages and reads them with a vision model (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: PdfVisionInput) -> dict[str, Any]:
        """Runs the vision pass over the target file/folder.

        Args:
            input: The start input (target, page selection, force, dry run, model,
                connector).

        Returns:
            The run report dict: target, kind (file | folder), applied, actions
            (per-file reports from vision_load_file / vision_store_result) and an
            optional note (e.g. truncation).
        """
        connector = input.connector
        listing = await list_targets(input.target_path, input.recursive, connector)
        result: dict[str, Any] = {
            "target": input.target_path,
            "kind": listing["kind"],
            "applied": input.apply_changes,
            "actions": [],
        }
        if listing.get("truncated"):
            result["note"] = "target list truncated"
        files = listing["files"]
        if not files:
            result["note"] = "no PDFs found"
            return result

        semaphore = asyncio.Semaphore(MAX_CONCURRENT_OCR)

        async def handle(file: dict[str, Any]) -> dict[str, Any]:
            async with semaphore:
                loaded = await vision_load_file(
                    file, input.pages, input.force, connector
                )
                if loaded.get("action") == "skipped":
                    return loaded
                try:
                    vision = await vision_ocr_pass(
                        loaded["local_path"], loaded["render_pages"], input.model
                    )
                    if vision.get("error"):
                        return {
                            "path": loaded["path"],
                            "action": "error",
                            "error": vision["error"],
                        }
                    return await vision_store_result(
                        loaded,
                        loaded["workdir"],
                        loaded["local_path"],
                        vision,
                        input.apply_changes,
                        connector,
                    )
                except Exception as exc:
                    shutil.rmtree(loaded.get("workdir", ""), ignore_errors=True)
                    return {
                        "path": loaded["path"],
                        "action": "error",
                        "error": str(exc) or exc.__class__.__name__,
                    }

        result["actions"] = list(await asyncio.gather(*(handle(f) for f in files)))
        return result
