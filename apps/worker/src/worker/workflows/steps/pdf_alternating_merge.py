"""Alternating merge of duplex pairs via the pairs start input.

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
back. "title" is optional, otherwise LLM naming (in the document's language).

For each entry: load both PDFs, check the page count, interleave front pages
in scan order with back pages in reverse order, name the target file
(explicit title or LLM from the combined OCR text) and upload it next to the
sources. With keep_original=true (opt-in) the source files are additionally
archived under .originals/pdf-alternating-merge/<target name>/; with the
default false they simply remain in place (Nextcloud file versioning covers
intermediate states) and are never deleted. The workflow is started directly
(Studio or chat) or called by pdf-scanner-processor as a child workflow.

Long activities (reading, merging, uploading) send activity heartbeats
and are retried automatically on worker restart.

connector: name of the file connector from FILE_CONNECTOR_NAMES (empty = default);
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

from worker.ocr import run_with_heartbeat
from worker.pdf_ops import (
    BACK_FILE_NAME,
    DEFAULT_FILE_CONNECTOR,
    FILE_CONNECTOR_NAMES,
    FRONT_FILE_NAME,
    build_filename,
    ensure_folder,
    extract_texts,
    file_client,
    file_connectors,
    http_get,
    http_put,
    load_naming_rules,
    merge_pdf_files,
    merge_texts,
    name_document,
    nc_call,
    originals_dir,
    pick_url,
    unique_filename,
)

logger = logging.getLogger("worker.pdf_alternating_merge")


MIN_TITLE_CONFIDENCE = 0.5
HEARTBEAT_TIMEOUT = timedelta(seconds=120)


class PdfAlternatingMergeInput(pydantic.BaseModel):
    """Start input: the pairs list directly (front/back/title per entry)."""

    pairs: list[dict[str, Any]]
    apply_changes: bool = True
    keep_original: bool = False
    """Opt-in backup (default false): with false the merged file is uploaded
    next to the sources, which stay in place (never deleted, no .originals
    copy); with true the sources are archived under
    .originals/pdf-alternating-merge/<target name>/."""
    model: str = "mistral-small-latest"
    connector: str = ""
    naming_rules: str = ""
    """Naming rules passed by a caller (e.g. the pdf-scanner-processor
    orchestrator, which already loaded the nearest AGENTS.md). When empty, the
    workflow loads the nearest AGENTS.md itself as before (standalone use)."""


def entry_error(entry: Any) -> str | None:
    """Validates a control-file entry; None means ok, otherwise an error message."""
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
    name="merge-list-folder-names",
    start_to_close_timeout=timedelta(minutes=5),
    retry_policy_max_attempts=2,
)
async def list_folder_names(folder_path: str, connector: str = "") -> list[str]:
    """File names (without folder) of the first level of folder_path."""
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
    name="merge-read-pair-texts",
    start_to_close_timeout=timedelta(minutes=15),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def read_pair_texts(
    front_path: str, back_path: str, connector: str = ""
) -> dict[str, Any]:
    """Loads both halves of a pair and returns combined text and page count."""
    nc = file_client(connector)
    workdir = tempfile.mkdtemp(prefix="pair-")
    try:
        texts = []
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
            page_texts, page_count = extract_texts(local)
            texts.append("\n".join(page_texts))
            pages.append(page_count)
        if pages[0] != pages[1]:
            raise ValueError(
                "page count mismatch: front "
                + str(pages[0])
                + ", back "
                + str(pages[1])
            )
        combined = merge_texts(texts[0], texts[1])
        return {
            "combined_text": combined,
            "has_text": bool(combined.strip()),
            "pages": pages[0],
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@workflows.activity(
    name="merge-apply-pair",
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
    """Merges a pair and uploads the target; archives the sources only with keep_original."""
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

        if keep_original:
            # Create the backup folder (including .originals/pdf-alternating-merge)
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
        return {
            "target": target_path,
            "archive_dir": archive_dir if keep_original else None,
            "pages": merged_pages,
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@workflows.workflow.define(
    name="pdf-alternating-merge",
    workflow_display_name="Alternating merge PDF duplex",
    workflow_description=(
        "Interleaves front/back pairs alternately into one PDF via the pairs "
        "start input. keep_original (default false) leaves the sources in "
        "place; true archives them under .originals/pdf-alternating-merge/."
    ),
    on_behalf_of=True,
    execution_timeout=timedelta(hours=1),
)
@uses_connectors(*file_connectors.values())
class PdfAlternatingMergeWorkflow:
    """Merge duplex pairs from the pairs start input (module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: PdfAlternatingMergeInput) -> dict[str, Any]:
        """Merges all pairs of the start input; results and errors in the run result."""
        connector = input.connector or DEFAULT_FILE_CONNECTOR
        if connector not in file_connectors:
            return {
                "applied": input.apply_changes,
                "error": (
                    f"unknown connector {input.connector!r}; available "
                    f"(FILE_CONNECTOR_NAMES): {FILE_CONNECTOR_NAMES}"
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
                infos = await read_pair_texts(front_str, back_str, connector)

                title = entry.get("title")
                naming: dict[str, Any]
                if isinstance(title, str) and title.strip():
                    naming = {"date": None, "title": title.strip(), "confidence": 1.0}
                elif infos["has_text"]:
                    if input.naming_rules.strip():
                        rules = input.naming_rules
                    else:
                        rules = (await load_naming_rules(folder, connector))["rules"]
                    naming = await name_document(
                        infos["combined_text"], input.model, rules
                    )
                    if (
                        naming["confidence"] < MIN_TITLE_CONFIDENCE
                        or not naming["title"]
                    ):
                        raise ValueError(
                            "naming insecure; please provide 'title' in the pairs entry"
                        )
                else:
                    raise ValueError(
                        "no text layer; please run pdf-ocr first "
                        "or provide 'title' in the pairs entry"
                    )

                target_name = unique_filename(
                    build_filename(naming["date"], naming["title"]), existing
                )
                target_path = folder + "/" + target_name

                if not input.apply_changes:
                    results.append(
                        {
                            "index": index,
                            "front": front,
                            "back": back,
                            "action": "planned",
                            "to": target_path,
                        }
                    )
                    continue

                archive_dir = (
                    originals_dir(folder, "pdf-alternating-merge")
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
                    "front": front,
                    "back": back,
                    "action": "merged",
                    "to": merged["target"],
                    "pages": merged["pages"],
                }
                if merged["archive_dir"]:
                    merged_entry["archive"] = merged["archive_dir"]
                results.append(merged_entry)
            except Exception as exc:
                message = str(exc) or exc.__class__.__name__
                results.append(
                    {
                        "index": index,
                        "front": front,
                        "back": back,
                        "action": "error",
                        "error": message,
                    }
                )

        return {
            "applied": input.apply_changes,
            "actions": results,
        }
