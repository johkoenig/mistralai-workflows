# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Ordered concatenation of several PDFs into one new PDF (pdf-merge).

Example start input:

    {
      "target_paths": [
        "/<scanner inbox>/2026-01-15 Doc Teil 1.pdf",
        "/<scanner inbox>/2026-01-15 Doc Teil 2.pdf"
      ],
      "output_path": "/<scanner inbox>/2026-01-15 Doc.pdf",
      "apply_changes": true
    }

The order of target_paths IS the page order of the result (plain
concatenation - no interleaving, that is pdf-duplex-merge; no OCR,
no compression). At least 2 inputs are required; merge order is semantic,
so there is deliberately no folder scan.

output_path is optional: when omitted, the result goes to the folder of the
first input with the name "<stem of first input>_merged.pdf". An existing
output file is never overwritten (collision suffix _2, _3, ...); a missing
parent folder is an error, folders are never created implicitly.

The sources are never deleted: with the default keep_original=false each
source moves to the trashbin of the output folder after a successful merge
(flat layout, collision suffix _2, _3, ...), so sources and result never sit
next to each other in the working folder; with keep_original=true (opt-in) a
copy of each source is parked under .originals/pdf-merge/ instead. Dry runs
never move anything.

Validation: fewer than 2 inputs, a non-PDF path, a missing/unreadable path or
a corrupt PDF produce error entries per input and NOTHING is written - partial
merges are never uploaded.

The result carries the output path/size, the total page count and per-input
page ranges for verification. apply_changes=false (dry run) reports the plan
(action "planned") without writing anything.

The workflow is started directly (Studio or chat). It is not called by
pdf-scanner-processor (the duplex case is covered by pdf-duplex-merge).

Long activities (reading, uploading) send activity heartbeats and are
retried automatically on worker restart.

connector: name of the file connector from FILE_CONNECTORS_NEXTCLOUD_MCP (empty = default);
with several active Nextcloud connectors the caller selects the target connector.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
from datetime import timedelta
from typing import Any

import pydantic
from mistralai import workflows
from mistralai.workflows.plugins.mistralai.connectors import uses_connectors

from worker.workflows.pdf.steps.pdf_ocr import is_pdf_name
from worker.workflows.util.ocr import run_with_heartbeat
from worker.workflows.util.pdf_ops import (
    DEFAULT_FILE_CONNECTOR,
    FILE_CONNECTORS_NEXTCLOUD_MCP,
    concat_pdf_files,
    extract_texts_bounded,
    file_client,
    file_connectors,
    http_get,
    http_put,
    listing_entries,
    move_to_trashbin,
    nc_call,
    originals_dir,
    park_original,
    pick_url,
    unique_filename,
)

logger = logging.getLogger("worker.pdf_merge")

# activity heartbeat timeout: a lost task is noticed within ~2x this and retried
HEARTBEAT_TIMEOUT = timedelta(seconds=120)

# suffix of the derived output name when output_path is omitted
DEFAULT_OUTPUT_SUFFIX = "_merged"


class PdfMergeInput(pydantic.BaseModel):
    """Start input of the pdf-merge workflow.

    Attributes:
        target_paths (list[str]): Ordered Nextcloud PDF paths (minimum 2); the
            list order is the page order of the result.
        output_path (str): Full path of the merged PDF. When empty, the folder
            of the first input with the name "<stem>_merged.pdf" is used. An
            existing file is never overwritten (collision suffix); a missing
            parent folder is an error.
        apply_changes (bool): False = dry run (validate and plan only).
        keep_original (bool): Opt-in backup (default false): with false the
            sources move to the output folder's .trashbin after a successful
            merge (never deleted); with true a copy of each source is parked
            under .originals/pdf-merge/.
        connector (str): File connector name (empty = default).
    """

    target_paths: list[str]
    output_path: str = ""
    apply_changes: bool = True
    keep_original: bool = False
    connector: str = ""


def validate_target_paths(target_paths: list[str]) -> list[dict[str, Any]]:
    """Per-input validation (pure): non-empty PDF paths.

    Args:
        target_paths (list[str]): The input paths to check.

    Returns:
        list[dict[str, Any]]: One dict per input: {"path": ..., "error": ...};
        error None means ok.
    """
    entries: list[dict[str, Any]] = []
    for path in target_paths:
        error: str | None = None
        if not isinstance(path, str) or not path.strip():
            error = "path missing"
        elif not is_pdf_name(path):
            error = f"not a PDF: {path}"
        entries.append({"path": path if isinstance(path, str) else "", "error": error})
    return entries


def default_output_path(target_paths: list[str]) -> str:
    """Derived output path: folder of the first input + "<stem>_merged.pdf".

    Args:
        target_paths (list[str]): Ordered input paths (first entry defines
            folder and stem).

    Returns:
        str: The derived output path (DEFAULT_OUTPUT_SUFFIX appended to the
        stem).
    """
    first = target_paths[0]
    folder = first.rsplit("/", 1)[0] if "/" in first else ""
    stem = first.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    prefix = f"{folder}/" if folder else ""
    return f"{prefix}{stem}{DEFAULT_OUTPUT_SUFFIX}.pdf"


@workflows.activity(
    name="merge-pdf-info",
    start_to_close_timeout=timedelta(minutes=10),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def merge_pdf_info(
    target_paths: list[str], connector: str = ""
) -> dict[str, Any]:
    """Downloads every input and reads its page count.

    Args:
        target_paths (list[str]): Ordered input paths.
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict {"inputs": [...]} with one entry per input: path,
        pages on success or error on failure.
    """
    nc = file_client(connector)
    workdir = tempfile.mkdtemp(prefix="mergeinfo-")
    try:
        inputs: list[dict[str, Any]] = []
        for path in target_paths:
            entry: dict[str, Any] = {"path": path}
            try:
                checkout = await nc_call(
                    nc,
                    "files_checkout",
                    {"path": path, "confirm": True, "confirm_shared": True},
                )
                local = os.path.join(workdir, f"{len(inputs)}-{os.path.basename(path)}")
                await run_with_heartbeat(
                    http_get,
                    pick_url(checkout, "download_url", "downloadUrl"),
                    local,
                    detail={"phase": "download", "file": os.path.basename(path)},
                )
                _pages, page_count = await extract_texts_bounded(local)
                entry["pages"] = page_count
            # EG-COD-40 trust boundary: per-input isolation; one opaque failure must not abort the remaining inputs (issues #276, #299)
            except Exception as exc:  # noqa: BLE001
                entry["error"] = str(exc) or exc.__class__.__name__
            inputs.append(entry)
        return {"inputs": inputs}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@workflows.activity(
    name="merge-pdf-check-folder",
    start_to_close_timeout=timedelta(minutes=5),
    retry_policy_max_attempts=2,
)
async def check_folder(folder: str, connector: str = "") -> dict[str, Any]:
    """Whether a folder exists and its first-level names (collision suffix).

    Args:
        folder (str): Folder path to check.
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict with exists (bool), names (sorted list of entry
        names) and error (only when the listing failed).
    """
    nc = file_client(connector)
    try:
        listing = await nc_call(nc, "files_list", {"path": folder})
    # EG-COD-40 trust boundary: opaque connector failure; folder check returns exists=false with error (issues #276, #299)
    except Exception as exc:  # noqa: BLE001
        return {
            "exists": False,
            "names": [],
            "error": str(exc) or exc.__class__.__name__,
        }
    names = {
        str(entry.get("name"))
        for entry in listing_entries(listing)
        if isinstance(entry, dict) and entry.get("name")
    }
    return {"exists": True, "names": sorted(names)}


@workflows.activity(
    name="merge-pdf-concat",
    start_to_close_timeout=timedelta(minutes=45),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def merge_pdf_concat(
    target_paths: list[str],
    output_path: str,
    keep_original: bool = False,
    connector: str = "",
) -> dict[str, Any]:
    """Downloads all inputs, concatenates them in order and uploads the result.

    Args:
        target_paths (list[str]): Ordered input paths (never deleted; moved to
            trashbin or backed up after the successful upload, see
            keep_original).
        output_path (str): Upload path of the merged PDF.
        keep_original (bool): False moves the sources to the output folder's
            .trashbin; true parks a copy of each under .originals/pdf-merge/.
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict with output, size (bytes), pages (total), inputs
        (per-input path plus its 1-based page range in the result), trashed /
        original.
    """
    nc = file_client(connector)
    workdir = tempfile.mkdtemp(prefix="mergeconcat-")
    try:
        locals_: list[str] = []
        for index, path in enumerate(target_paths):
            checkout = await nc_call(
                nc,
                "files_checkout",
                {"path": path, "confirm": True, "confirm_shared": True},
            )
            local = os.path.join(workdir, f"{index}-{os.path.basename(path)}")
            await run_with_heartbeat(
                http_get,
                pick_url(checkout, "download_url", "downloadUrl"),
                local,
                detail={"phase": "download", "file": os.path.basename(path)},
            )
            locals_.append(local)

        merged = os.path.join(workdir, "merged.pdf")
        page_count, ranges = concat_pdf_files(locals_, merged)
        size = os.path.getsize(merged)

        upload = await nc_call(
            nc,
            "files_upload",
            {
                "path": output_path,
                "size": size,
                "confirm": True,
                "confirm_shared": True,
            },
        )
        await run_with_heartbeat(
            http_put,
            pick_url(upload, "upload_url", "uploadUrl"),
            merged,
            detail={"phase": "upload", "file": os.path.basename(output_path)},
        )
        out_folder = output_path.rsplit("/", 1)[0] if "/" in output_path else ""
        trashed: list[str] = []
        original_root: str | None = None
        if keep_original:
            original_root = originals_dir(out_folder, "pdf-merge")
            for path in target_paths:
                await park_original(nc, path, original_root)
        else:
            for path in target_paths:
                trashed.append(await move_to_trashbin(nc, path, out_folder))
        return {
            "output": output_path,
            "size": size,
            "pages": page_count,
            "inputs": [
                {"path": path, "range": list(ranges[i])}
                for i, path in enumerate(target_paths)
            ],
            "trashed": trashed,
            "original": original_root,
        }
    # EG-COD-40 trust boundary: opaque connector failure must not raise; error flows on as structured result (issues #276, #299)
    except Exception as exc:  # noqa: BLE001
        return {
            "output": output_path,
            "action": "error",
            "error": str(exc) or exc.__class__.__name__,
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "PDF: Merge",
    "description": "Concatenates an ordered list of PDFs into one new PDF (list order = page order).",
}


@workflows.workflow.define(
    name="pdf-merge",
    on_behalf_of=True,
    execution_timeout=timedelta(hours=1),
)
@uses_connectors(*file_connectors.values())
class PdfMergeWorkflow:
    """Ordered concatenation of PDFs (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: PdfMergeInput) -> dict[str, Any]:
        """Validates the inputs, plans the output path and merges (all or nothing).

        Args:
            input (PdfMergeInput): The start input (target_paths, output_path,
                switches, connector).

        Returns:
            dict[str, Any]: The uniform run report: target (output path), kind
            "file", applied and actions (exactly one entry with path, output,
            action (merged | planned | error), inputs, pages, size); on
            validation errors nothing is written.
        """

        def _abort(
            error: str, output_path: str = "", inputs: list[Any] | None = None
        ) -> dict[str, Any]:
            """Build the abort result for a failed merge.

            Args:
                error (str): The error message.
                output_path (str): The intended output path.
                inputs (list[Any] | None): The input entries involved.

            Returns:
                dict[str, Any]: The abort result entry.
            """
            return {
                "target": output_path or input.output_path,
                "kind": "file",
                "applied": False,
                "actions": [
                    {
                        "path": input.target_paths[0] if input.target_paths else "",
                        "action": "error",
                        "error": error,
                        "inputs": inputs if inputs is not None else [],
                    }
                ],
                "error": error,
            }

        connector = input.connector or DEFAULT_FILE_CONNECTOR
        if connector not in file_connectors:
            return _abort(
                f"unknown connector {input.connector!r}; available "
                f"(FILE_CONNECTORS_NEXTCLOUD_MCP): {FILE_CONNECTORS_NEXTCLOUD_MCP}"
            )

        checked = validate_target_paths(input.target_paths)
        if len(input.target_paths) < 2:
            return _abort("at least 2 target_paths are required", inputs=checked)
        if any(entry["error"] for entry in checked):
            return _abort(
                "invalid target_paths (see per-input errors); nothing written",
                inputs=checked,
            )

        info = await merge_pdf_info(input.target_paths, connector)
        inputs: list[dict[str, Any]] = []
        for entry in info["inputs"]:
            inputs.append(
                {
                    "path": entry["path"],
                    "pages": entry.get("pages"),
                    "error": entry.get("error"),
                }
            )
        if any(entry.get("error") for entry in inputs):
            return _abort(
                "unreadable input(s) (see per-input errors); nothing written",
                inputs=inputs,
            )

        # output path: explicit or derived; parent folder must exist
        output_path = input.output_path.strip() or default_output_path(
            input.target_paths
        )
        folder = output_path.rsplit("/", 1)[0] if "/" in output_path else ""
        folder_info = await check_folder(folder, connector)
        if not folder_info["exists"]:
            return _abort(
                f"parent folder does not exist: {folder or '(root)'}; "
                "folders are never created implicitly",
                output_path=output_path,
                inputs=inputs,
            )
        name = output_path.rsplit("/", 1)[-1]
        output_path = (
            f"{folder}/{unique_filename(name, set(folder_info['names']))}"
            if folder
            else unique_filename(name, set(folder_info["names"]))
        )

        total_pages = sum(int(entry["pages"]) for entry in inputs)
        ranges: list[tuple[int, int]] = []
        start = 1
        for entry in inputs:
            count = int(entry["pages"])
            ranges.append((start, start + count - 1))
            entry["range"] = [start, start + count - 1]
            start += count

        if not input.apply_changes:
            return {
                "target": output_path,
                "kind": "file",
                "applied": False,
                "actions": [
                    {
                        "path": input.target_paths[0],
                        "output": output_path,
                        "action": "planned",
                        "pages": total_pages,
                        "inputs": inputs,
                    }
                ],
            }

        result = await merge_pdf_concat(
            input.target_paths, output_path, input.keep_original, connector
        )
        return {
            "target": result["output"],
            "kind": "file",
            "applied": True,
            "actions": [
                {
                    "path": input.target_paths[0],
                    "output": result["output"],
                    "action": "merged",
                    "size": result["size"],
                    "pages": result["pages"],
                    "inputs": result["inputs"],
                    "trashed": result["trashed"],
                    "original": result["original"],
                }
            ],
        }
