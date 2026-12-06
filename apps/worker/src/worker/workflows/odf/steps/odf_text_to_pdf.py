"""Convert ODF text documents (ODT/OTT) to PDF with LibreOffice headless (odf-text-to-pdf).

target_path is either a single ODF text file (.odt/.ott, case insensitive)
or a folder; with recursive=true also all subfolders. In folder mode the
.originals folder is never descended into, so backups are never reprocessed.
At most MAX_FILES_PER_RUN files are processed per run (the rest is reported).

Per file the document is downloaded, converted with
`soffice --headless --convert-to pdf` in a temp dir, and the resulting PDF is
uploaded next to the source as <stem>.pdf. The source file is read-only and
is never modified or deleted. Existing files are never overwritten: on a name
collision the target gets a counter suffix (_2, _3, ...).

apply_changes=false (dry run) converts fully and reports the plan
(action "planned" with the target name), but writes nothing back.

The workflow is started manually (Studio, chat, or MCP execute_workflow); it
is not called by any other workflow (standalone step of the odf area, #94).

connector: name of the file connector from FILE_CONNECTOR_NAMES (empty = default);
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

from worker.workflows.util.convert import (
    build_soffice_command,
    is_odf_text_name,
    looks_like_pdf,
    pdf_target_name,
    run_soffice,
)
from worker.workflows.util.ocr import run_with_heartbeat
from worker.workflows.util.pdf_ops import (
    DEFAULT_FILE_CONNECTOR,
    FILE_CONNECTOR_NAMES,
    ORIGINALS_DIR_NAME,
    file_client,
    file_connectors,
    http_get,
    http_put,
    list_names,
    listing_entries,
    nc_call,
    pick_url,
    unique_filename,
)

logger = logging.getLogger("worker.odf_text_to_pdf")

MAX_FILES_PER_RUN = 200
MAX_CONCURRENT_CONVERT = int(os.environ.get("MAX_CONCURRENT_CONVERT", "2"))
# activity heartbeat timeout: a lost task is noticed within ~2x this and retried
HEARTBEAT_TIMEOUT = timedelta(seconds=120)


class OdfTextToPdfInput(pydantic.BaseModel):
    """Start input of the odf-text-to-pdf workflow.

    Attributes:
        target_path: Single ODF text file (.odt/.ott) or a folder to convert.
        recursive: Also process subfolders (folder mode).
        apply_changes: False = dry run (report as planned, write nothing).
        connector: File connector name (empty = default).
    """

    target_path: str
    recursive: bool = False
    apply_changes: bool = True
    connector: str = ""


def split_entries(
    folder: str, entries: list[Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Splits a folder listing into ODF text files and subfolder paths.

    The .originals folder is skipped: backups stored there are never
    reprocessed, even with recursive=true.

    Args:
        folder: The folder the listing belongs to (paths are built from it).
        entries: Raw files_list entries.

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
            if name != ORIGINALS_DIR_NAME:
                subfolders.append(f"{folder}/{name}")
        elif is_odf_text_name(name):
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
    target_path: str, recursive: bool, connector: str = ""
) -> dict[str, Any]:
    """Lists a single ODF text file or a folder (contents) as conversion targets.

    Args:
        target_path: File or folder path in Nextcloud.
        recursive: Also descend into subfolders (folder mode).
        connector: File connector name (empty = default).

    Returns:
        Dict with kind ("file" | "folder"), files (target dicts with name,
        path, size), total (all found ODF text files) and truncated (True when
        more than MAX_FILES_PER_RUN were found; only the first
        MAX_FILES_PER_RUN are returned).
    """
    nc = file_client(connector)
    if is_odf_text_name(target_path):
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


async def _convert_file_inner(
    entry: dict[str, Any],
    apply_changes: bool,
    nc: Any,
) -> dict[str, Any]:
    """Downloads an ODF text file, converts it to PDF and uploads the result (or plans).

    Args:
        entry: File dict with name and path (as built by list_targets).
        apply_changes: False = dry run.
        nc: ConnectorClient of the file connector.

    Returns:
        The per-file report dict with path, to, size and action
        (converted | planned | error). The source file is never modified.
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

        out_dir = os.path.join(workdir, "out")
        os.mkdir(out_dir)
        out_path = os.path.join(out_dir, pdf_target_name(entry["name"]))
        run = await run_soffice(
            build_soffice_command(local, out_dir), out_path, base=entry["name"]
        )
        report: dict[str, Any] = {"path": entry["path"], "size": entry.get("size", 0)}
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
        report["to"] = target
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
) -> dict[str, Any]:
    """Converts one ODF text file completely (activity odf-convert-file).

    Log wrapper around _convert_file_inner.

    Args:
        entry: File dict with name and path (as built by list_targets).
        apply_changes: False = dry run.
        connector: File connector name (empty = default).

    Returns:
        The per-file report dict (see _convert_file_inner).
    """
    nc = file_client(connector)
    logger.info("converting %s (apply=%s)", entry["path"], apply_changes)
    report = await _convert_file_inner(entry, apply_changes, nc)
    logger.info(
        "%s -> %s (%s)",
        entry["path"],
        report.get("action"),
        report.get("to") or report.get("error") or "ok",
    )
    return report


@workflows.workflow.define(
    name="odf-text-to-pdf",
    on_behalf_of=True,
    execution_timeout=timedelta(hours=3),
)
@uses_connectors(*file_connectors.values())
class OdfTextToPdfWorkflow:
    """Convert ODF text files (ODT/OTT) of one file or a folder to PDF (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: OdfTextToPdfInput) -> dict[str, Any]:
        """Collects the targets and converts them with bounded parallelism.

        Args:
            input: The start input (target, switches, connector).

        Returns:
            The run report dict: target, kind (file | folder | error), applied,
            actions (per-file reports) and an optional note (e.g. truncation at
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
                    f"(FILE_CONNECTOR_NAMES): {FILE_CONNECTOR_NAMES}"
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
                f"{listing['total']} ODF text files found, limit is "
                f"{MAX_FILES_PER_RUN} per run; the rest was not processed"
            )
        files = listing["files"]
        if not files:
            result["note"] = "no ODF text files (.odt/.ott) found"
            return result

        semaphore = asyncio.Semaphore(MAX_CONCURRENT_CONVERT)

        async def handle(file: dict[str, Any]) -> dict[str, Any]:
            async with semaphore:
                try:
                    return await convert_file(file, input.apply_changes, connector)
                except Exception as exc:
                    return {
                        "path": file["path"],
                        "action": "error",
                        "error": str(exc) or exc.__class__.__name__,
                    }

        result["actions"] = list(await asyncio.gather(*(handle(f) for f in files)))
        return result
