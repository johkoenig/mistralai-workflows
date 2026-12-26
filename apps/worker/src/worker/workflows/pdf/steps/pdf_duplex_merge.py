# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Duplex merge of front/back pairs via the pairs start input (alternating interleave).

Example:
    {
      "pairs": [
        {"front": "/<scanner inbox>/2026-01-15 Example A Front.pdf",
         "back":  "/<scanner inbox>/2026-01-15 Example A Back.pdf",
         "title": "2026-01-15 Invoice A"}
      ],
      "apply_changes": true
    }

Results and errors appear in the run result; no file is read or written
back. "title" is optional; without it the merged file is named after the
front file: "<front stem>_merged.pdf".

For each entry: load both PDFs, check that the page counts match, interleave
front pages in scan order with back pages in reverse order and upload the
result next to the sources under a deterministic name (explicit title ->
"<title>.pdf", otherwise "<front stem>_merged.pdf"; collisions get _2, _3,
...). With keep_original=true (opt-in) the source files
are additionally archived under .originals/pdf-duplex-merge/<target
name>/; with the default false they move to the folder's .trashbin after a
successful merge (never deleted, collision suffix _2, _3, ...). Dry runs never
move anything. The workflow
is started directly (Studio or chat) or called by pdf-scanner-processor as a
child workflow.

Long activities (reading, merging, uploading) send activity heartbeats
and are retried automatically on worker restart.

connector: name of the file connector from FILE_CONNECTORS_NEXTCLOUD_MCP (empty = default);
with several active Nextcloud connectors the caller selects the target connector.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
from datetime import timedelta
from typing import Any, cast

import pydantic
from mistralai import workflows
from mistralai.workflows.plugins.mistralai.connectors import uses_connectors

from worker.workflows.util.ocr import run_with_heartbeat
from worker.workflows.util.pdf_ops import (
    BACK_FILE_NAME,
    DEFAULT_FILE_CONNECTOR,
    FILE_CONNECTORS_NEXTCLOUD_MCP,
    FRONT_FILE_NAME,
    ensure_folder,
    file_client,
    file_connectors,
    http_get,
    http_put,
    merge_pdf_files,
    move_to_trashbin,
    nc_call,
    originals_dir,
    pdf_page_count_bounded,
    pick_url,
    sanitize_title,
    unique_filename,
)

logger = logging.getLogger("worker.pdf_duplex_merge")


# activity heartbeat timeout: a lost task is noticed within ~2x this and retried
HEARTBEAT_TIMEOUT = timedelta(seconds=120)


class PdfDuplexMergeInput(pydantic.BaseModel):
    """Start input of the pdf-duplex-merge workflow.

    Attributes:
        pairs (list[dict[str, Any]]): The pairs to merge; each entry needs
            "front" and "back" (PDF paths in Nextcloud) and may carry an
            explicit "title" for the merged file (otherwise
            "<front stem>_merged.pdf").
        apply_changes (bool): False = dry run (plan only, write nothing).
        keep_original (bool): Opt-in backup (default false): with false the
            merged file is uploaded next to the sources, which stay in place
            (never deleted, no .originals copy); with true the sources are
            archived under .originals/pdf-duplex-merge/<target name>/.
        connector (str): File connector name (empty = default).
    """

    pairs: list[dict[str, Any]]
    apply_changes: bool = True
    keep_original: bool = False
    connector: str = ""


def entry_error(entry: Any) -> str | None:
    """Validates one pairs entry.

    Args:
        entry (Any): One entry of the pairs list (any type).

    Returns:
        str | None: None when the entry is valid, otherwise an error message.
    """
    if not isinstance(entry, dict):
        return "entry is not an object"
    front = entry.get("front")
    back = entry.get("back")
    if not isinstance(front, str) or not front.strip():
        return 'path "front" missing'
    if not isinstance(back, str) or not back.strip():
        return 'path "back" missing'
    if not front.lower().endswith(".pdf") or not back.lower().endswith(".pdf"):
        return "front and back must be PDFs"
    return None


@workflows.activity(
    name="duplex-list-folder-names",
    start_to_close_timeout=timedelta(minutes=5),
    retry_policy_max_attempts=2,
)
async def list_folder_names(folder_path: str, connector: str = "") -> list[str]:
    """File names (without folder) of the first level of a folder.

    Args:
        folder_path (str): Folder to list.
        connector (str): File connector name (empty = default).

    Returns:
        list[str]: List of file names (subfolders excluded).
    """
    nc = file_client(connector)
    result = await nc_call(nc, "files_list", {"path": folder_path})
    entries = (
        result
        if isinstance(result, list)
        else next((v for v in result.values() if isinstance(v, list)), [])
    )
    return [
        cast("str", e.get("name"))
        for e in entries
        if isinstance(e, dict) and not e.get("isDir") and e.get("name")
    ]


@workflows.activity(
    name="duplex-check-pair-pages",
    start_to_close_timeout=timedelta(minutes=15),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def check_pair_pages(front_path: str, back_path: str, connector: str = "") -> int:
    """Loads both halves of a pair and checks that their page counts match.

    Page-count parse only (pdf_page_count_bounded) - no text extraction:
    merging needs no text layer, and no text ever reaches an LLM here.

    Args:
        front_path (str): Front PDF in Nextcloud.
        back_path (str): Back PDF in Nextcloud.
        connector (str): File connector name (empty = default).

    Returns:
        int: The page count per side (front and back are equal).

    Raises:
        ValueError: When the page counts of front and back differ.
    """
    nc = file_client(connector)
    workdir = tempfile.mkdtemp(prefix="pair-")
    try:
        pages = []
        for path in (front_path, back_path):
            checkout = await nc_call(
                nc,
                "files_checkout",
                {"path": path, "confirm": True, "confirm_shared": True},
            )
            local = os.path.join(workdir, os.path.basename(path))
            await run_with_heartbeat(
                http_get,
                pick_url(checkout, "download_url", "downloadUrl"),
                local,
                detail={"phase": "download", "file": os.path.basename(path)},
            )
            pages.append(await pdf_page_count_bounded(local))
        if pages[0] != pages[1]:
            raise ValueError(
                "page count mismatch: front "
                + str(pages[0])
                + ", back "
                + str(pages[1])
            )
        return pages[0]
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@workflows.activity(
    name="duplex-apply-pair",
    start_to_close_timeout=timedelta(minutes=45),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def apply_pair(
    front_path: str,
    back_path: str,
    target_path: str,
    archive_dir: str,
    keep_original: bool = False,
    connector: str = "",
) -> dict[str, Any]:
    """Merges a pair and uploads the target; archives the sources only with keep_original.

    Args:
        front_path (str): Front PDF in Nextcloud.
        back_path (str): Back PDF in Nextcloud (reverse order).
        target_path (str): Upload path of the merged PDF.
        archive_dir (str): Backup folder for the sources (only used when
            keep_original is true).
        keep_original (bool): True moves the sources into archive_dir (as
            FrontPages.pdf / BackPages_reversed.pdf); false moves them to the
            folder's trashbin after the successful upload (never deletes).
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict with target, archive_dir (None when
        keep_original is false), trashed (list of trashbin paths when
        keep_original is false) and pages (total page count of the merged
        PDF).
    """
    nc = file_client(connector)
    workdir = tempfile.mkdtemp(prefix="mergepair-")
    try:
        locals_: list[str] = []
        for path in (front_path, back_path):
            checkout = await nc_call(
                nc,
                "files_checkout",
                {"path": path, "confirm": True, "confirm_shared": True},
            )
            local = os.path.join(workdir, os.path.basename(path))
            await run_with_heartbeat(
                http_get,
                pick_url(checkout, "download_url", "downloadUrl"),
                local,
                detail={"phase": "download", "file": os.path.basename(path)},
            )
            locals_.append(local)

        merged = os.path.join(workdir, "merged.pdf")
        merged_pages = merge_pdf_files(locals_[0], locals_[1], merged)
        merged_size = os.path.getsize(merged)

        upload = await nc_call(
            nc,
            "files_upload",
            {
                "path": target_path,
                "size": merged_size,
                "confirm": True,
                "confirm_shared": True,
            },
        )
        await run_with_heartbeat(
            http_put,
            pick_url(upload, "upload_url", "uploadUrl"),
            merged,
            detail={"phase": "upload", "file": os.path.basename(target_path)},
        )

        trashed: list[str] = []
        if keep_original:
            # Create the backup folder (including .originals/pdf-duplex-merge)
            # idempotently; an already existing folder is fine.
            await ensure_folder(nc, archive_dir)
            await nc_call(
                nc,
                "files_move",
                {
                    "from": front_path,
                    "to": archive_dir + "/" + FRONT_FILE_NAME,
                    "confirm": True,
                    "confirm_shared": True,
                },
            )
            await nc_call(
                nc,
                "files_move",
                {
                    "from": back_path,
                    "to": archive_dir + "/" + BACK_FILE_NAME,
                    "confirm": True,
                    "confirm_shared": True,
                },
            )
        else:
            # keep_original=false: sources move to the trashbin after the
            # successful merge, so source and result never sit next to each
            # other in the working folder (never deleted, collision suffix)
            folder = front_path.rsplit("/", 1)[0] if "/" in front_path else ""
            trashed.append(await move_to_trashbin(nc, front_path, folder))
            trashed.append(await move_to_trashbin(nc, back_path, folder))
        return {
            "target": target_path,
            "archive_dir": archive_dir if keep_original else None,
            "trashed": trashed,
            "pages": merged_pages,
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "PDF: Duplex Merge",
    "description": "Interleaves front/back page pairs alternately into one PDF, directly from a pairs input.",
}


@workflows.workflow.define(
    name="pdf-duplex-merge",
    on_behalf_of=True,
    execution_timeout=timedelta(hours=1),
)
@uses_connectors(*file_connectors.values())
class PdfDuplexMergeWorkflow:
    """Merge duplex pairs from the pairs start input (module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: PdfDuplexMergeInput) -> dict[str, Any]:
        """Merges all pairs of the start input.

        Args:
            input (PdfDuplexMergeInput): The start input (pairs, switches,
                connector).

        Returns:
            dict[str, Any]: The uniform run report: target, kind "pairs",
            applied and actions (per pair: path, output, action, pages) and
            error when the run aborted early.

        Raises:
            ValueError: When a pairs entry is invalid.
        """
        connector = input.connector or DEFAULT_FILE_CONNECTOR
        if connector not in file_connectors:
            return {
                "target": "pairs",
                "kind": "pairs",
                "applied": False,
                "actions": [],
                "error": (
                    f"unknown connector {input.connector!r}; available "
                    f"(FILE_CONNECTORS_NEXTCLOUD_MCP): {FILE_CONNECTORS_NEXTCLOUD_MCP}"
                ),
            }

        results: list[dict[str, Any]] = []
        for index, entry in enumerate(input.pairs):
            front = entry.get("front") if isinstance(entry, dict) else None
            back = entry.get("back") if isinstance(entry, dict) else None
            try:
                error = entry_error(entry)
                if error:
                    raise ValueError(error)
                front_str = cast("str", front)
                back_str = cast("str", back)
                # str ops only: the workflow sandbox restricts os.path
                # (Nextcloud paths always use "/")
                folder = front_str.rsplit("/", 1)[0] if "/" in front_str else ""
                existing = set(await list_folder_names(folder, connector))
                # page-count check only; a merger needs no text layer (no AI
                # naming anymore, issue #100)
                await check_pair_pages(front_str, back_str, connector)

                title = entry.get("title")
                if isinstance(title, str) and title.strip():
                    # sanitize_title never returns an empty string (fallback "Document")
                    base_name = f"{sanitize_title(title.strip())}.pdf"
                else:
                    front_name = front_str.rsplit("/", 1)[-1]
                    stem = (
                        front_name[: -len(".pdf")]
                        if front_name.lower().endswith(".pdf")
                        else front_name
                    )
                    base_name = f"{stem}_merged.pdf"
                target_name = unique_filename(base_name, existing)
                target_path = folder + "/" + target_name

                if not input.apply_changes:
                    results.append(
                        {
                            "index": index,
                            "path": front,
                            "front": front,
                            "back": back,
                            "action": "planned",
                            "output": target_path,
                        }
                    )
                    continue

                archive_dir = (
                    originals_dir(folder, "pdf-duplex-merge")
                    + "/"
                    + target_name[: -len(".pdf")]
                    if input.keep_original
                    else ""
                )
                merged = await apply_pair(
                    front_str,
                    back_str,
                    target_path,
                    archive_dir,
                    input.keep_original,
                    connector,
                )
                merged_entry: dict[str, Any] = {
                    "index": index,
                    "path": front,
                    "front": front,
                    "back": back,
                    "action": "merged",
                    "output": merged["target"],
                    "pages": merged["pages"],
                }
                if merged["archive_dir"]:
                    merged_entry["archive"] = merged["archive_dir"]
                if merged.get("trashed"):
                    merged_entry["trashed"] = merged["trashed"]
                results.append(merged_entry)
            # EG-COD-40 trust boundary: per-file isolation; one opaque failure must not abort the batch (issues #276, #299)
            except Exception as exc:  # noqa: BLE001
                message = str(exc) or exc.__class__.__name__
                results.append(
                    {
                        "index": index,
                        "path": front if isinstance(front, str) else "",
                        "front": front,
                        "back": back,
                        "action": "error",
                        "error": message,
                    }
                )

        return {
            "target": "pairs",
            "kind": "pairs",
            "applied": input.apply_changes,
            "actions": results,
        }
