# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Vision OCR step (pdf-vision) - roadmap point G, reworked in #218.

Renders pages of a scanned PDF (300 dpi JPEG by default, see
vision-ocr-pass in pdf_ops.py) and reads them with a vision-capable chat
model (base64 JPEG parts). Besides the printed transcription (Markdown,
tables as pipe tables) the model also reports the document type and
non-printed elements (handwriting, stamps, signatures, checkboxes with
position and verbatim content); those land in the sidecar and the run
report only. The vision text feeds duplex detection, split planning and
naming in the orchestrator - it never replaces the PDF's searchable text
layer (that stays Tesseract's job; chat vision returns no coordinates, so
no vision-based text layer, non-goal).

Standalone use: target_path (single PDF or folder), optional inclusive
1-based page range (start_page/end_page), apply_changes (dry run plans
everything and writes nothing), model (empty = PDF_VISION_MODEL env, default
mistral-small-latest).

The vision pass reads all pages of the range by default: a present-but-broken
text layer is exactly the case pdf-vision exists for, so pages with an
existing text layer are no longer skipped (#218). The page count per file
is capped by MAX_VISION_PAGES.

Result storage (apply_changes=true): a single Markdown sidecar <name>.md
next to the PDF with a metadata header (source file, model, confidence, run
date, processed page range), one "## Page N" section per processed page and
a trailing "## Detected elements" section. Never overwrites: sidecar name
collisions get _2, _3, ... suffixes. The source PDF is never modified - the
sidecar is the only output.
"""

from __future__ import annotations

import asyncio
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
    read_text_info_bounded,
    run_with_heartbeat,
)
from worker.workflows.util.pdf_ops import (
    MAX_CONCURRENT_OCR,
    file_client,
    file_connectors,
    http_get,
    list_names,
    nc_call,
    ocr_quality_metrics,
    pick_url,
    unique_filename,
    vision_ocr_pass,
)

# activity heartbeat timeout: a lost task is noticed within ~2x this and retried
HEARTBEAT_TIMEOUT = timedelta(seconds=120)

logger = logging.getLogger("worker.pdf_vision")


class PdfVisionInput(pydantic.BaseModel):
    """Start input of the pdf-vision workflow.

    Attributes:
        target_path (str): Single PDF or folder to process.
        recursive (bool): Also process subfolders (folder mode).
        start_page (int | None): First page to read (1-based, inclusive); None
            = 1.
        end_page (int | None): Last page to read (1-based, inclusive); None =
            last page.
        apply_changes (bool): False = dry run (report as planned, write
            nothing).
        model (str): Vision model override (empty = PDF_VISION_MODEL env
            knob).
        connector (str): File connector name (empty = default).
    """

    target_path: str
    recursive: bool = False
    start_page: int | None = None
    end_page: int | None = None
    apply_changes: bool = True
    model: str = ""  # empty -> PDF_VISION_MODEL env knob
    connector: str = ""


def resolve_page_range(
    page_count: int, start_page: int | None, end_page: int | None
) -> tuple[list[int], str | None]:
    """Resolves the inclusive 1-based page range to vision-read.

    Args:
        page_count (int): Total page count of the PDF.
        start_page (int | None): First page to read (1-based); None means 1.
        end_page (int | None): Last page to read (inclusive); None means
            page_count.

    Returns:
        tuple[list[int], str | None]: Tuple (pages, error): pages is the list
        of 1-based page numbers to read; error is a message when the range is
        invalid (pages then empty).
    """
    start = start_page if start_page is not None else 1
    end = end_page if end_page is not None else page_count
    if not 1 <= start <= end <= page_count:
        return [], (
            f"invalid page range start_page={start_page} end_page={end_page} "
            f"for a {page_count}-page document (need 1 <= start <= end <= {page_count})"
        )
    return list(range(start, end + 1)), None


def build_vision_markdown(
    source_name: str,
    vision: dict[str, Any],
    page_range: dict[str, int] | None = None,
    run_date: str | None = None,
) -> str:
    """Builds the Markdown sidecar document for one vision pass result.

    Layout: a metadata header table (source file, model, confidence, run date,
    processed page range), one "## Page N" section per processed page with
    the page transcription (Markdown, tables as pipe tables, as returned by
    the model), and a trailing "## Detected elements" section listing
    handwriting, stamps, signatures and checkboxes with page, position and
    verbatim content.

    Args:
        source_name (str): File name of the source PDF.
        vision (dict[str, Any]): The vision_ocr_pass result (pages,
            pages_text, model, confidence, elements, ...).
        page_range (dict[str, int] | None): Optional {"start", "end"} of the
            processed 1-based range.
        run_date (str | None): ISO timestamp; defaults to now.

    Returns:
        str: The sidecar document as a Markdown string.
    """
    pages: list[int] = list(vision.get("pages") or [])
    pages_text: dict[str, str] = vision.get("pages_text") or {}
    date = run_date or datetime.now().astimezone().isoformat(timespec="seconds")
    lines = [
        f"# Vision OCR: {source_name}",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Source file | `{source_name}` |",
        f"| Model | {vision.get('model') or ''} |",
        f"| Confidence | {vision.get('confidence')} |",
        f"| Run date | {date} |",
    ]
    if page_range:
        lines.append(f"| Pages processed | {page_range['start']}-{page_range['end']} |")
    lines.append("")
    for page in pages:
        lines.append(f"## Page {page}")
        lines.append("")
        lines.append(str(pages_text.get(str(page), "") or ""))
        lines.append("")
    elements: list[dict[str, Any]] = list(vision.get("elements") or [])
    lines.append("## Detected elements")
    lines.append("")
    if elements:
        for element in elements:
            lines.append(
                f"- **{element.get('kind') or 'element'}** (page "
                f"{element.get('page')}, {element.get('position') or 'position unknown'}): "
                f"{element.get('content') or ''}"
            )
    else:
        lines.append("None detected.")
    lines.append("")
    return "\n".join(lines)


@workflows.activity(
    name="vision-load-file",
    start_to_close_timeout=timedelta(minutes=10),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def vision_load_file(
    entry: dict[str, Any],
    start_page: int | None,
    end_page: int | None,
    connector: str = "",
) -> dict[str, Any]:
    """Downloads one PDF and resolves the inclusive page range to vision-read.

    All pages of the range are read: pages with an existing (even broken) text
    layer are no longer skipped (#218). The range is validated against the
    real page count; an invalid range is a per-file error.

    Args:
        entry (dict[str, Any]): File dict with name and path (as built by
            list_targets).
        start_page (int | None): First page to read (1-based, inclusive); None
            = 1.
        end_page (int | None): Last page to read (inclusive); None = last
            page.
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict with action ("vision_pass" | "error"), path, name,
        local_path, workdir, page_count, has_text, render_pages, page_range
        and ocr_quality; "error" carries only path, action, error and
        ocr_quality.

    Raises:
        Exception: When the download or the PDF inspection fails.
    """
    nc = file_client(connector)
    workdir = tempfile.mkdtemp(prefix="pdfvision-")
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
        info = await read_text_info_bounded(local)
        quality = ocr_quality_metrics(info["pages"])
        render_pages, range_error = resolve_page_range(
            info["page_count"], start_page, end_page
        )
        if range_error:
            shutil.rmtree(workdir, ignore_errors=True)
            return {
                "path": entry["path"],
                "action": "error",
                "error": range_error,
                "ocr_quality": quality,
            }
        return {
            "path": entry["path"],
            "name": entry["name"],
            "action": "vision_pass",
            "local_path": local,
            "workdir": workdir,
            "page_count": info["page_count"],
            "has_text": info["has_text"],
            "render_pages": render_pages,
            "page_range": {"start": render_pages[0], "end": render_pages[-1]},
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
    """Stores a vision result as a Markdown sidecar next to the PDF.

    With apply_changes=true a single sidecar <name>.md is written next to the
    PDF (metadata header, one section per processed page, detected-elements
    section); the source PDF is never modified - the sidecar is the only output
    and never replaces the PDF's text layer. With apply_changes=false (dry
    run) only the plan is reported. Cleans up the workdir.

    Args:
        entry (dict[str, Any]): The loaded file dict (from vision_load_file).
        workdir (str): Temp dir of the loaded file (removed afterwards).
        local_path (str): Local path of the downloaded PDF.
        vision (dict[str, Any]): The vision_ocr_pass result.
        apply_changes (bool): False = dry run.
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: The report dict with path, action (vision_pass |
        planned), pages, page_range, model, confidence, low_confidence, text,
        sidecar, document_type and elements.
    """
    nc = file_client(connector)
    try:
        folder = os.path.dirname(entry["path"])
        stem = entry["name"].rsplit(".", 1)[0]
        sidecar = f"{folder}/{stem}.md"
        report: dict[str, Any] = {
            "path": entry["path"],
            "action": "planned" if not apply_changes else "vision_pass",
            "pages": vision.get("pages", []),
            "page_range": entry.get("page_range"),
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
        markdown = build_vision_markdown(entry["name"], vision, entry.get("page_range"))
        taken = await list_names(nc, folder)
        sidecar = f"{folder}/{unique_filename(os.path.basename(sidecar), taken)}"
        await nc_call(
            nc,
            "files_create",
            {
                "path": sidecar,
                "content": markdown,
                "confirm": True,
                "confirm_shared": True,
            },
        )
        report["sidecar"] = sidecar
        return report
    # EG-COD-40 trust boundary: opaque connector failure must not raise; error flows on as structured result (issues #276, #299)
    except Exception as exc:  # noqa: BLE001
        return {
            "path": entry["path"],
            "action": "error",
            "error": str(exc) or exc.__class__.__name__,
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@workflows.activity(
    name="vision-cleanup-workdir",
    start_to_close_timeout=timedelta(minutes=5),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
)
async def vision_cleanup_workdir(workdir: str) -> dict[str, Any]:
    """Removes the temp workdir of a loaded file outside workflow code (#365).

    Filesystem cleanup must never run inside workflow code: the Temporal
    workflow sandbox forbids it and aborts the run with
    RestrictedWorkflowAccessError. This activity is the cleanup path for the
    failure branches of the workflow (vision pass error, activity failure);
    vision_load_file and vision_store_result keep their own cleanup on their
    success and error paths.

    Args:
        workdir (str): Temp dir created by vision_load_file; an empty or
            already removed dir is valid input.

    Returns:
        dict[str, Any]: Dict with workdir and action "cleaned".
    """
    if workdir:
        # same pattern as the other cleanups in this module: ignore_errors
        # swallows OS errors, no trust-boundary catch is needed
        shutil.rmtree(workdir, ignore_errors=True)
    return {"workdir": workdir, "action": "cleaned"}


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "PDF: Vision OCR",
    "description": "Reads PDF pages with a vision model and writes a Markdown sidecar next to the PDF.",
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
            input (PdfVisionInput): The start input (target, page range, dry
                run, model, connector).

        Returns:
            dict[str, Any]: The run report dict: target, kind (file | folder),
            applied, actions (per-file reports from vision_load_file /
            vision_store_result) and an optional note (e.g. truncation).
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
            """Process one file entry under the concurrency limit.

            On failure the workdir cleanup runs in the vision-cleanup-workdir
            activity, never in workflow code (#365).

            Args:
                file (dict[str, Any]): The file entry to process.

            Returns:
                dict[str, Any]: The per-file vision result.
            """
            async with semaphore:
                loaded = await vision_load_file(
                    file, input.start_page, input.end_page, connector
                )
                if loaded.get("action") == "error":
                    return loaded
                try:
                    vision = await vision_ocr_pass(
                        loaded["local_path"], loaded["render_pages"], input.model
                    )
                    if vision.get("error"):
                        await vision_cleanup_workdir(loaded.get("workdir", ""))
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
                # EG-COD-40 trust boundary: per-file isolation; one opaque failure must not abort the batch (issues #276, #299)
                except Exception as exc:  # noqa: BLE001
                    await vision_cleanup_workdir(loaded.get("workdir", ""))
                    return {
                        "path": loaded["path"],
                        "action": "error",
                        "error": str(exc) or exc.__class__.__name__,
                    }

        result["actions"] = list(await asyncio.gather(*(handle(f) for f in files)))
        return result
