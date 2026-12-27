# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""PDF scanner processor: orchestrates the step workflows over a scanner inbox.

The target is given at start via the required target_path: a scanner inbox
folder or a single PDF file anywhere in Nextcloud. There is no deployment-side
default - a missing target_path is an input validation error at start. A folder
target keeps the scanner-inbox semantics (first level only,
Scan.pdf/ScanNNNN.pdf name filter); an explicit file target bypasses the name
filter entirely and runs through the full pipeline.

connector: name of the file connector from FILE_CONNECTORS_NEXTCLOUD_MCP (empty =
default); with several active Nextcloud MCP connectors the caller selects the
target connector.

Pipeline (per run, first folder level only), built from the single-purpose step
workflows in workflows/steps/ - each step is also directly triggerable on its own:

1. Find new scans "Scan.pdf" / "ScanNNNN.pdf" and, only with keep_original=true
   (opt-in, default false), park a copy of each raw scan under
   <folder>/.originals/pdf-scanner-processor/ before anything modifies it.
2. Step pdf-ocr on the whole folder with keep_original=false
   (with_pages_text=true): PDFs without a text layer get OCR (Tesseract,
   deskew, page rotation); the result replaces the file in Nextcloud. The raw
   scans are already backed up in step 1, so the child needs no own backup -
   every child call passes keep_original explicitly (Backup strategy, see
   ARCHITECTURE.md). The step returns per file page count, has_text, text
   snippets and an OCR quality flag, so step 3 needs no second download.
2.5. Step pdf-compress on the whole folder with keep_original=false
   (step switch compress, default true for the scanner-inbox flow): scans are
   recompressed with Ghostscript, never downsampled below 300 dpi, replaced
   only above min_savings. Runs BEFORE the vision fallback, so the Markdown
   sidecar written by pdf-vision lands on the compressed file; merged/split
   artifacts inherit the compression from their sources. keep_original=false
   because step 1 already parked the raw scans.
2.6. Vision fallback (roadmap G): results flagged low_confidence go through
   the pdf-vision step (pages rendered and read by a vision model, capped by
   MAX_VISION_PAGES). In pipeline mode pdf-ocr also assesses the existing text
   layer of skipped files (#44), so garbage text layers from earlier OCR runs
   are caught as well. The vision text then feeds detection, split planning and
   naming - it never replaces the PDF text layer.
3. Detect front/back pairs from the OCR metadata (analyze-scan-file only as
   fallback for uncovered files): structural prefilter (consecutive scan
   order, same page count, size ratio 0.5-2.0, both with text), then the LLM
   activity front-back-check decides by content (acceptance >= 0.7). The
   detection is name-independent: front and back of one duplex document can
   get completely different names (date only on page 1, invoice spillover).
4. Step pdf-duplex-merge per confirmed pair with the intermediate title
   "Scan_merged_<N>.pdf" (N = larger scan number of the pair), keep_original=false:
   the sources stay in place (the raw scans are already backed up in step 1).
5. Split planning inline via the plan_split activity per unit - BEFORE naming:
   splitting is content-based, not name-based. The pdf-split child is spawned
   only when a split is actually confirmed, then with fixed split_at and
   titles=None (no AI naming inside the child - the parts get deterministic
   "<stem>_XX-YY.pdf" names that step 6 renames to "..._processed.pdf").
6. Deterministic naming, no LLM and no folder AGENTS.md (the folder's
   AGENTS.md must never influence the workflow - prompt injection, issue #88):
   every final artifact keeps its original name and only gets a "_processed"
   suffix - "Scan.pdf" -> "Scan_processed.pdf", a merged pair ->
   "<stem>_merged_processed.pdf", split parts -> "<stem>_processed.pdf",
   "<stem>_processed_2.pdf", ... (unique_filename). Rename only.

apply_changes=false (dry run) plans everything and writes nothing.
Step switches: compress=false skips step 2.5, vision_fallback=false skips step 2.6, merge_front_back=false skips step 4, split_parts=false skips step 5. vision_model overrides the PDF_VISION_MODEL env knob; quality/pdfa are passed to the pdf-compress child.

Child workflows get deterministic execution IDs ({run}-{step}-{item}), so a
replayed run reuses the existing child executions instead of duplicating them.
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

from worker.workflows.pdf.steps.pdf_compress import (
    PdfCompressInput,
    PdfCompressWorkflow,
)
from worker.workflows.pdf.steps.pdf_duplex_merge import (
    PdfDuplexMergeInput,
    PdfDuplexMergeWorkflow,
)
from worker.workflows.pdf.steps.pdf_ocr import PdfOcrInput, PdfOcrWorkflow
from worker.workflows.pdf.steps.pdf_split import (
    PdfSplitInput,
    PdfSplitWorkflow,
    resolve_plan,
)
from worker.workflows.pdf.steps.pdf_vision import PdfVisionInput, PdfVisionWorkflow
from worker.workflows.util.compress import DEFAULT_PROFILE
from worker.workflows.util.ocr import (
    OCR_LANGUAGES,
    read_text_info_bounded,
    run_with_heartbeat,
)
from worker.workflows.util.pdf_ops import (
    DEFAULT_FILE_CONNECTOR,
    FILE_CONNECTORS_NEXTCLOUD_MCP,
    FRONT_BACK_MIN_CONFIDENCE,
    MAX_CONCURRENT_OCR,
    TEXT_SNIPPET_CHARS,
    detect_front_back,
    file_client,
    file_connectors,
    front_back_check,
    http_get,
    listing_entries,
    merge_texts,
    merged_processed_name,
    merged_scan_name,
    nc_call,
    originals_dir,
    pages_part_name,
    park_original,
    part_ranges,
    pick_url,
    plan_split,
    processed_name,
    scan_order,
    unique_filename,
)

# own workflow name; used for the .originals/pdf-scanner-processor/ backup subfolder
WORKFLOW_NAME = "pdf-scanner-processor"

# activity heartbeat timeout: a lost task is noticed within ~2x this and retried
HEARTBEAT_TIMEOUT = timedelta(seconds=120)

logger = logging.getLogger("worker.pdf_scanner_processor")


class PdfScannerProcessorInput(pydantic.BaseModel):
    """Start input of the pdf-scanner-processor workflow.

    Attributes:
        target_path (str): Folder or a single PDF file; required start input -
            there is no default.
        apply_changes (bool): False = dry run (plan only, write nothing).
        model (str): Mistral chat model for the LLM steps (front/back check,
            split planning, vision).
        connector (str): File connector name (empty = default).
        merge_front_back (bool): Step switch for step 4 (pair merge).
        split_parts (bool): Step switch for step 5 (split planning).
        vision_fallback (bool): Step switch for step 2.6 (vision fallback).
        vision_model (str): Vision model override (empty = PDF_VISION_MODEL
            env knob).
        keep_original (bool): Opt-in backup (default false): with true every
            raw scan is parked under .originals/pdf-scanner-processor/ in
            step 1; with false no backup is made. The steps replace/merge in
            place and Nextcloud file versioning covers intermediate states.
        compress (bool): Step switch for step 2.5 (default true in the
            scanner-inbox flow; raw scans are the common case there). Scanner-
            inbox flow compresses the scans right after OCR (step 2.5): raw
            scans are the common case there, and the 300 dpi floor keeps every
            file OCR/vision-capable.
        quality (str): Compression quality passed to the pdf-compress child
            (empty = child default "archive").
        pdfa (bool): PDF/A-3 switch passed to the pdf-compress child.
        ocr_languages (str): OCR languages for the pdf-ocr child (Tesseract
            codes, default deu+eng; scanner-inbox runs can set deu to roughly
            halve OCR time).
    """

    target_path: str
    apply_changes: bool = True
    model: str = "mistral-small-latest"
    connector: str = ""
    merge_front_back: bool = True
    split_parts: bool = True
    vision_fallback: bool = True
    vision_model: str = ""  # empty -> PDF_VISION_MODEL env knob in the pdf-vision step
    keep_original: bool = False
    compress: bool = True
    quality: str = ""  # empty -> quality default of pdf-compress (archive)
    pdfa: bool = False
    ocr_languages: str = OCR_LANGUAGES


# Step workflows of the pipeline, called as child workflows; tests substitute
# the entries with fakes.
def unwrap_child_result(raw: Any) -> dict[str, Any]:
    """Unwraps the result of an execute_workflow(..., wait=False) handle.

    Awaiting such a handle resolves either to the plain child result dict or to
    a {"result": <dict>} wrapper (observed in the test worker); callers must
    never see the wrapper. Every step workflow of the pipeline returns
    dict[str, Any], so a non-dict handle result violates the child contract.

    Args:
        raw (Any): The awaited handle result.

    Returns:
        dict[str, Any]: The plain child result.

    Raises:
        TypeError: When the awaited handle result is not a dict.
    """
    if isinstance(raw, dict) and set(raw) == {"result"}:
        raw = raw["result"]
    if not isinstance(raw, dict):
        raise TypeError(
            f"child workflow result must be a dict, got {type(raw).__name__}"
        )
    return raw


STEPS: dict[str, type[Any]] = {
    "ocr": PdfOcrWorkflow,
    "merge": PdfDuplexMergeWorkflow,
    "split": PdfSplitWorkflow,
    "vision": PdfVisionWorkflow,
    "compress": PdfCompressWorkflow,
}


@workflows.activity(name="list-scan-files", start_to_close_timeout=timedelta(minutes=5))
async def list_scan_files(folder_path: str, connector: str = "") -> dict[str, Any]:
    """Lists the inbox folder: found scans and all existing file names.

    Args:
        folder_path (str): Inbox folder to list (first level only).
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict with folder, scans (dicts with name, path, size,
        etag, order - sorted by scan number) and existing_names (all
        first-level file names, used for collision checks).
    """
    nc = file_client(connector)
    result = await nc_call(nc, "files_list", {"path": folder_path})
    scans: list[dict[str, Any]] = []
    existing_names: list[str] = []
    for entry in listing_entries(result):
        if not isinstance(entry, dict):
            continue
        name = entry.get("name", "")
        if entry.get("isDir"):
            continue
        existing_names.append(name)
        order = scan_order(name)
        if order is None:
            continue
        scans.append(
            {
                "name": name,
                "path": entry.get("path") or f"{folder_path.rstrip('/')}/{name}",
                "size": int(entry.get("size") or 0),
                "etag": entry.get("etag"),
                "order": order,
            }
        )
    scans.sort(key=lambda s: s["order"])
    return {"folder": folder_path, "scans": scans, "existing_names": existing_names}


@workflows.activity(
    name="probe-target",
    start_to_close_timeout=timedelta(minutes=5),
    retry_policy_max_attempts=2,
)
async def probe_target(target: str, connector: str = "") -> dict[str, Any]:
    """Resolves one target_path entry to a folder or an explicit PDF file.

    The parent folder is listed once and the target name looked up, so a
    non-existent target is a clean per-target error and a directory passed as
    a file target is caught here as well. Explicit file targets must be PDFs
    (case-insensitive); the name filter is bypassed for them by design.

    Args:
        target (str): One target_path segment (folder or file path).
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict with target and kind "folder" (path,
        existing_names) or "file" (path, name, size, etag, existing_names of
        the parent folder), or kind "error" with a credential-free error
        message.
    """
    nc = file_client(connector)
    name = target.rsplit("/", 1)[-1]
    parent = target.rsplit("/", 1)[0] if "/" in target else ""
    result = await nc_call(nc, "files_list", {"path": parent})
    entries = [entry for entry in listing_entries(result) if isinstance(entry, dict)]
    existing_names = [
        str(entry.get("name", "")) for entry in entries if not entry.get("isDir")
    ]
    entry = next((e for e in entries if e.get("name") == name), None)
    if entry is None:
        return {
            "target": target,
            "kind": "error",
            "error": f"target {target!r} does not exist",
        }
    if entry.get("isDir"):
        return {
            "target": target,
            "kind": "folder",
            "path": target,
            "existing_names": existing_names,
        }
    if not name.lower().endswith(".pdf"):
        return {
            "target": target,
            "kind": "error",
            "error": f"explicit target {target!r} is not a PDF (.pdf required)",
        }
    return {
        "target": target,
        "kind": "file",
        "path": entry.get("path") or target,
        "name": name,
        "size": int(entry.get("size") or 0),
        "etag": entry.get("etag"),
        "existing_names": existing_names,
    }


@workflows.activity(
    name="analyze-scan-file",
    start_to_close_timeout=timedelta(minutes=15),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def analyze_scan_file(
    entry: dict[str, Any], connector: str = ""
) -> dict[str, Any]:
    """Downloads a scan and returns page count, text-layer info and a text snippet.

    Args:
        entry (dict[str, Any]): Scan dict as built by list_scan_files (needs
            path, name, order).
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict with name, path, size, etag, order, page_count,
        has_text and text (combined page texts, capped at
        TEXT_SNIPPET_CHARS).
    """
    nc = file_client(connector)
    workdir = tempfile.mkdtemp(prefix="scan-")
    try:
        logger.info("analyzing %s", entry["path"])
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
        logger.info(
            "analysis done: %s (text=%s pages=%s)",
            entry["name"],
            info["has_text"],
            info["page_count"],
        )
        return {
            "name": entry["name"],
            "path": entry["path"],
            "size": os.path.getsize(local),
            "etag": entry.get("etag"),
            "order": entry["order"],
            "page_count": info["page_count"],
            "has_text": info["has_text"],
            "text": "\n".join(info["pages"])[:TEXT_SNIPPET_CHARS],
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@workflows.activity(
    name="backup-scan-file",
    start_to_close_timeout=timedelta(minutes=5),
    retry_policy_max_attempts=2,
)
async def backup_scan_file(from_path: str, connector: str = "") -> dict[str, Any]:
    """Parks a copy of a raw scan under .originals/pdf-scanner-processor/.

    Runs before anything modifies the scan (pipeline step 1).

    Args:
        from_path (str): Scan path in Nextcloud.
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict with from and backup (the created backup path;
        never overwrites - name collisions get a _2, _3, ... suffix).
    """
    nc = file_client(connector)
    try:
        backup = await park_original(
            nc, from_path, originals_dir(os.path.dirname(from_path), WORKFLOW_NAME)
        )
        return {"from": from_path, "backup": backup}
    # EG-COD-40 trust boundary: opaque connector failure must not raise; error flows on as structured result (issues #276, #299)
    except Exception as exc:  # noqa: BLE001
        return {
            "from": from_path,
            "action": "error",
            "error": str(exc) or exc.__class__.__name__,
        }


@workflows.activity(
    name="rename-scan-file",
    start_to_close_timeout=timedelta(minutes=5),
    retry_policy_max_attempts=1,
)
async def rename_scan_file(
    from_path: str, to_path: str, connector: str = ""
) -> dict[str, Any]:
    """Renames a file via files_move.

    Args:
        from_path (str): Current path in Nextcloud.
        to_path (str): New path in Nextcloud.
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict with from and to.
    """
    nc = file_client(connector)
    await nc_call(
        nc,
        "files_move",
        {"from": from_path, "to": to_path, "confirm": True, "confirm_shared": True},
    )
    return {"from": from_path, "to": to_path}


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "PDF: Scan Inbox",
    "description": "End-to-end processing of a scanner inbox: OCR of new scans, duplex merge, deterministic naming.",
}


@workflows.workflow.define(
    name="pdf-scanner-processor",
    on_behalf_of=True,
    execution_timeout=timedelta(hours=6),
)
@uses_connectors(*file_connectors.values())
class PdfScannerProcessorWorkflow:
    """Orchestrates the step workflows over the scanner inbox (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: PdfScannerProcessorInput) -> dict[str, Any]:
        """Runs the pipeline: park raw scans, OCR, compress, vision fallback, detect, merge, split, name.

        See the module docstring for the exact step order. Child workflows are
        spawned with deterministic execution IDs ({run}-{step}-{item}), so a
        replayed run reuses existing child executions instead of duplicating them.

        Args:
            input (PdfScannerProcessorInput): The start input (target_path,
                step switches, model, connector).

        Returns:
            dict[str, Any]: The uniform run report: target, kind (folder |
            file), applied, actions (per target/file/step) and error when the
            run aborted early.
        """
        raw_target = input.target_path.strip().rstrip("/")
        if not raw_target:
            return {
                "target": "",
                "kind": "error",
                "applied": False,
                "actions": [],
                "error": ("target_path missing: pass it as a required start input"),
            }
        connector = input.connector or DEFAULT_FILE_CONNECTOR
        if connector not in file_connectors:
            return {
                "target": raw_target,
                "kind": "error",
                "applied": False,
                "actions": [],
                "error": (
                    f"unknown connector {input.connector!r}; available "
                    f"(FILE_CONNECTORS_NEXTCLOUD_MCP): {FILE_CONNECTORS_NEXTCLOUD_MCP}"
                ),
            }
        # Deterministic per run (stable on replay) as prefix of the child IDs.
        run_id = workflows.workflow.uuid4().hex[:12]

        actions: list[dict[str, Any]] = []
        semaphore = asyncio.Semaphore(MAX_CONCURRENT_OCR)

        # Resolve the single target to a folder or an explicit PDF file; a
        # broken target is a clean error and aborts the run.
        probe = await probe_target(raw_target, connector)
        if probe["kind"] == "error":
            return {
                "target": raw_target,
                "kind": "error",
                "applied": False,
                "actions": [
                    {
                        "path": raw_target,
                        "action": "error",
                        "error": probe["error"],
                    }
                ],
                "error": probe["error"],
            }
        run_kind = probe["kind"]
        # taken file names per folder, for collision-free deterministic naming
        folder_taken: dict[str, set[str]] = {}
        scans: list[dict[str, Any]] = []
        pair_groups: list[set[str]] = []
        ocr_targets: list[str] = [probe["path"]]
        if probe["kind"] == "folder":
            listing = await list_scan_files(probe["path"], connector)
            folder_taken[probe["path"]] = set(listing["existing_names"])
            pair_groups.append({s["path"] for s in listing["scans"]})
            scans.extend(listing["scans"])
        else:
            parent = probe["path"].rsplit("/", 1)[0] if "/" in probe["path"] else ""
            folder_taken.setdefault(parent, set()).update(probe["existing_names"])
            order = scan_order(probe["name"])
            entry = {
                "name": probe["name"],
                "path": probe["path"],
                "size": probe["size"],
                "etag": probe["etag"],
                "order": order if order is not None else 0,
            }
            scans.append(entry)
            pair_groups.append({probe["path"]})
        if not scans:
            return {
                "target": raw_target,
                "kind": run_kind,
                "applied": input.apply_changes,
                "actions": actions,
                "note": "no processable scan targets found",
            }

        # 1) Park the raw scans before anything modifies them (only on the
        #    explicit opt-in keep_original=true, never in a dry run); parallel
        #    with the shared semaphore.
        if input.apply_changes and input.keep_original:

            async def backup_bounded(scan: dict[str, Any]) -> dict[str, Any]:
                """Back up one scan file under the concurrency limit.

                Args:
                    scan (dict[str, Any]): The scan entry to back up.

                Returns:
                    dict[str, Any]: The backup result.
                """
                async with semaphore:
                    return await backup_scan_file(scan["path"], connector)

            backups = list(await asyncio.gather(*(backup_bounded(s) for s in scans)))
            for scan, backup in zip(scans, backups, strict=True):
                actions.append(
                    {
                        "step": "backup",
                        "from": scan["path"],
                        "backup": backup["backup"],
                    }
                )

        # 2) OCR every target via the pdf-ocr step (folder or single file, the
        #    step accepts both); it returns per-file text metadata
        #    (with_pages_text) so step 3 needs no second download.
        ocr_meta: dict[str, dict[str, Any]] = {}
        for index, ocr_target in enumerate(ocr_targets):
            ocr_result = await workflows.workflow.execute_workflow(
                STEPS["ocr"],
                PdfOcrInput(
                    target_path=ocr_target,
                    recursive=False,
                    # The orchestrator parks every raw scan under
                    # .originals/pdf-scanner-processor/ (step 1); children must not
                    # back up again - the switch is passed explicitly on every child
                    # call, no child relies on step defaults.
                    keep_original=False,
                    apply_changes=input.apply_changes,
                    with_pages_text=True,
                    languages=input.ocr_languages,
                    connector=connector,
                ),
                execution_id=f"{run_id}-ocr-{index}",
            )
            actions.append({"step": "ocr", "result": ocr_result})
            for ocr_action in ocr_result.get("actions", []):
                if ocr_action.get("path"):
                    ocr_meta[ocr_action["path"]] = ocr_action

        # 2.5) Compression (default on for the scanner-inbox flow): shrink the
        #      scans right after OCR, before the vision fallback (so the
        #      Markdown sidecar written by pdf-vision lands on the compressed
        #      file). The 300 dpi floor keeps every file OCR/vision-capable.
        #      keep_original=false is passed explicitly: step 1 already parked
        #      the raw scans.
        if input.compress:
            for index, compress_target in enumerate(ocr_targets):
                compress_result = await workflows.workflow.execute_workflow(
                    STEPS["compress"],
                    PdfCompressInput(
                        target_path=compress_target,
                        recursive=False,
                        quality=input.quality or DEFAULT_PROFILE,
                        pdfa=input.pdfa,
                        keep_original=False,
                        apply_changes=input.apply_changes,
                        connector=connector,
                    ),
                    execution_id=f"{run_id}-compress-{index}",
                )
                actions.append({"step": "compress", "result": compress_result})

        # 2.6) Vision fallback (roadmap G): only OCR results flagged
        #      low_confidence go through the pdf-vision step (all pages of the
        #      file, page-capped via MAX_VISION_PAGES; #218) - not every scan,
        #      to keep vision cost bounded. The vision text then feeds
        #      detection, split planning and naming - it never replaces the
        #      PDF text layer.
        vision_map: dict[str, dict[str, Any]] = {}
        if input.vision_fallback:
            flagged = [
                action
                for action in ocr_meta.values()
                if (action.get("ocr_quality") or {}).get("low_confidence")
            ]

            async def vision_bounded(
                index: int, action: dict[str, Any]
            ) -> dict[str, Any]:
                """Run the vision step for one scan under the concurrency limit.

                Args:
                    index (int): The scan index.
                    action (dict[str, Any]): The prepared vision action.

                Returns:
                    dict[str, Any]: The vision step result.
                """
                async with semaphore:
                    handle = await workflows.workflow.execute_workflow(
                        STEPS["vision"],
                        PdfVisionInput(
                            target_path=action["path"],
                            apply_changes=input.apply_changes,
                            model=input.vision_model,
                            connector=connector,
                        ),
                        execution_id=f"{run_id}-vision-{index}",
                        wait=False,
                    )
                    result = unwrap_child_result(await handle)
                entry = result["actions"][0] if result.get("actions") else {}
                return {
                    "step": "vision",
                    "target": action.get("path"),
                    "action": entry.get("action", "error"),
                    "model": entry.get("model"),
                    "confidence": entry.get("confidence"),
                    "low_confidence": entry.get("low_confidence"),
                    "result": result,
                }

            vision_actions = list(
                await asyncio.gather(
                    *(vision_bounded(i, action) for i, action in enumerate(flagged))
                )
            )
            actions.extend(vision_actions)
            for vision_action in vision_actions:
                entry = (
                    vision_action.get("result", {}).get("actions", [{}])[0]
                    if vision_action.get("result")
                    else {}
                )
                if vision_action["action"] in ("vision_pass", "planned") and entry.get(
                    "text"
                ):
                    vision_map[vision_action["target"]] = entry

        # 3) Text metadata comes from the pdf-ocr step result (no re-download);
        #    analyze-scan-file only as fallback for scans the OCR step did not
        #    cover. Then detect front/back pairs (per adjacency group).

        async def metadata_bounded(scan: dict[str, Any]) -> dict[str, Any]:
            """Enrich one scan with its OCR metadata under the concurrency limit.

            Args:
                scan (dict[str, Any]): The scan entry to enrich.

            Returns:
                dict[str, Any]: The enriched scan entry.
            """
            action = ocr_meta.get(scan["path"])
            if action and action.get("has_text") is not None and "text" in action:
                item = {
                    **scan,
                    "page_count": action.get("pages", 0),
                    "has_text": action["has_text"],
                    "text": action["text"],
                    "pages_text": action.get("pages_text") or [action["text"]],
                    "low_confidence": bool(
                        (action.get("ocr_quality") or {}).get("low_confidence", False)
                    ),
                }
                vision = vision_map.get(scan["path"])
                if vision and vision.get("text"):
                    # Vision text feeds detection/split/naming (never the PDF
                    # text layer).
                    item["text"] = vision["text"][:TEXT_SNIPPET_CHARS]
                    pages_text = vision.get("pages_text") or {}
                    item["pages_text"] = [
                        pages_text.get(str(number), "")
                        for number in sorted((int(k) for k in pages_text), key=int)
                    ] or [item["text"]]
                    item["vision_used"] = True
                return item
            async with semaphore:
                return await analyze_scan_file(scan, connector)

        analyzed = list(await asyncio.gather(*(metadata_bounded(s) for s in scans)))

        # No AGENTS.md is loaded or passed anywhere: folder naming rules must never
        # reach an LLM prompt of this workflow (prompt injection, issue #88). The
        # children get explicit titles/split plans, so they never load it either.

        pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
        if input.merge_front_back:
            # Adjacency is defined per group: scan order inside each folder
            # target, target list order across the explicit file targets.
            candidates = [
                pair
                for paths in pair_groups
                for pair in detect_front_back(
                    [item for item in analyzed if item["path"] in paths]
                )
            ]

            async def check_bounded(
                pair: tuple[dict[str, Any], dict[str, Any]],
            ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
                """Check one front/back pair under the concurrency limit.

                Args:
                    pair (tuple[dict[str, Any], dict[str, Any]]): The front and
                        back scan entries.

                Returns:
                    tuple[dict[str, Any], dict[str, Any], dict[str, Any]]: The
                        pair entries plus the check result.
                """
                first, second = pair
                async with semaphore:
                    check = await front_back_check(
                        first["text"], second["text"], input.model
                    )
                return first, second, check

            checks = list(await asyncio.gather(*(check_bounded(p) for p in candidates)))
            for first, second, check in checks:
                accepted = (
                    check["is_front_back"]
                    and check["confidence"] >= FRONT_BACK_MIN_CONFIDENCE
                )
                if accepted:
                    pairs.append((first, second))
                actions.append(
                    {
                        "step": "front-back",
                        "files": [first["name"], second["name"]],
                        "action": "pair" if accepted else "no_pair",
                        "confidence": check["confidence"],
                        "reason": check["reason"],
                    }
                )

        # 4) Merge confirmed pairs via the pdf-duplex-merge step (parallel),
        #    intermediate name Scan_merged_<N>.pdf (N = larger scan number).
        paired_paths = {f["path"] for pair in pairs for f in pair}
        units: list[dict[str, Any]] = [
            {
                "kind": "single",
                "files": [item],
                "path": item["path"],
                "text": item["text"],
                "page_count": item.get("page_count", 0),
                "pages_text": item.get("pages_text") or [item.get("text", "")],
                "low_confidence": item.get("low_confidence", False),
                "vision_used": item.get("vision_used", False),
            }
            for item in analyzed
            if item["path"] not in paired_paths
        ]

        if pairs:

            async def merge_bounded(
                index: int, first: dict[str, Any], second: dict[str, Any]
            ) -> dict[str, Any]:
                """Merge one front/back pair under the concurrency limit.

                Args:
                    index (int): The pair index.
                    first (dict[str, Any]): The front scan entry.
                    second (dict[str, Any]): The back scan entry.

                Returns:
                    dict[str, Any]: The merge result.
                """
                front_name = str(first["name"])
                front_stem = (
                    front_name[: -len(".pdf")]
                    if front_name.lower().endswith(".pdf")
                    else front_name
                )
                if scan_order(front_name) is None:
                    # explicit file pair: intermediate name from the front file stem
                    title = f"{front_stem}_merged.pdf"
                else:
                    title = merged_scan_name([first["order"], second["order"]])
                merge_folder = (
                    first["path"].rsplit("/", 1)[0] if "/" in first["path"] else ""
                )
                merge_input = PdfDuplexMergeInput(
                    pairs=[
                        {
                            "front": first["path"],
                            "back": second["path"],
                            "title": title,
                        }
                    ],
                    apply_changes=input.apply_changes,
                    keep_original=False,
                    connector=connector,
                )
                async with semaphore:
                    handle = await workflows.workflow.execute_workflow(
                        STEPS["merge"],
                        merge_input,
                        execution_id=f"{run_id}-merge-{index}",
                        wait=False,
                    )
                    result = unwrap_child_result(await handle)
                entry = result["actions"][0] if result.get("actions") else {}
                return {
                    "step": "merge",
                    "files": [first["name"], second["name"]],
                    "action": entry.get("action", "error"),
                    "output": entry.get("output") or f"{merge_folder}/{title}",
                    "archive": entry.get("archive"),
                    "pages": entry.get("pages"),
                    "error": entry.get("error"),
                    "keep_original": merge_input.keep_original,
                }

            merge_actions = list(
                await asyncio.gather(
                    *(
                        merge_bounded(i, first, second)
                        for i, (first, second) in enumerate(pairs)
                    )
                )
            )
            actions.extend(merge_actions)
            for merge_action, (first, second) in zip(merge_actions, pairs, strict=True):
                if merge_action["action"] in ("merged", "planned"):
                    units.append(
                        {
                            "kind": "merged",
                            "files": [first, second],
                            "path": merge_action["output"],
                            "text": merge_texts(first["text"], second["text"]),
                            "page_count": first.get("page_count", 0)
                            + second.get("page_count", 0),
                            "pages_text": (first.get("pages_text") or [])
                            + (second.get("pages_text") or []),
                        }
                    )
                else:
                    # Merge failed: both halves stay as individual scans.
                    for f in (first, second):
                        units.append(
                            {
                                "kind": "single",
                                "files": [f],
                                "path": f["path"],
                                "text": f["text"],
                                "page_count": f.get("page_count", 0),
                                "pages_text": f.get("pages_text")
                                or [f.get("text", "")],
                            }
                        )

        # 5) Split planning inline via the plan_split activity (parallel) - BEFORE
        #    naming: splitting is content-based, not name-based, and the parts
        #    are named from the plan, so naming the pre-split file first would be
        #    a wasted LLM call. The pdf-split child is spawned only when a split
        #    is actually confirmed (with fixed split_at + titles, so the child
        #    does not plan again).
        split_results: list[dict[str, Any]] = []
        if input.split_parts:

            async def plan_bounded(index: int, unit: dict[str, Any]) -> dict[str, Any]:
                """Plan the split for one unit under the concurrency limit.

                Args:
                    index (int): The unit index.
                    unit (dict[str, Any]): The scan unit to plan.

                Returns:
                    dict[str, Any]: The split plan result.
                """
                pages_text = unit.get("pages_text") or [unit.get("text", "")]
                async with semaphore:
                    plan = await plan_split(
                        pages_text,
                        unit.get("page_count", len(pages_text)),
                        None,
                        input.model,
                    )
                kind, details = resolve_plan(plan)
                record: dict[str, Any] = {
                    "step": "split",
                    "files": [f["name"] for f in unit["files"]],
                    "target": unit["path"],
                    "action": kind,
                    "plan": {
                        "split_at": details.get("split_at", plan.get("split_at", [])),
                        "titles": details.get("titles", plan.get("titles")),
                        "confidence": plan.get("confidence", 0.0),
                        "needs_input": plan.get("needs_input", False),
                        "question": details.get("question") or plan.get("question"),
                    },
                }
                spawn = kind == "split" and not (
                    unit["kind"] == "merged" and not input.apply_changes
                )
                if spawn:
                    # Confirmed split: hand the fixed plan to the pdf-split child.
                    async with semaphore:
                        handle = await workflows.workflow.execute_workflow(
                            STEPS["split"],
                            PdfSplitInput(
                                target_path=unit["path"],
                                split_at=details["split_at"],
                                # deterministic part names ("<stem>_XX-YY.pdf");
                                # step 6 renames the parts to "..._processed.pdf"
                                titles=None,
                                apply_changes=input.apply_changes,
                                keep_original=False,
                                model=input.model,
                                connector=connector,
                            ),
                            execution_id=f"{run_id}-split-{index}",
                            wait=False,
                        )
                        result = unwrap_child_result(await handle)
                    split_actions = result.get("actions") or []
                    record["action"] = (
                        split_actions[0].get("action", kind) if split_actions else kind
                    )
                    record["result"] = result
                elif kind == "split":
                    # Dry run, merged unit: the merged file is only planned, not
                    # created, so no child - report the confirmed plan as planned.
                    record["action"] = "planned"
                return record

            split_results = list(
                await asyncio.gather(
                    *(plan_bounded(i, unit) for i, unit in enumerate(units))
                )
            )
            actions.extend(split_results)

        # 6) Deterministic naming - no LLM, no folder AGENTS.md (issue #88): every
        #    final artifact keeps its original name and only gets a "_processed"
        #    suffix, so it is visible that the orchestrator ran over it.
        #    Merged pair -> "<stem>_merged_processed.pdf"; split parts ->
        #    "<stem>_processed.pdf", "<stem>_processed_2.pdf", ... Rename only.
        for unit in units:
            if unit["kind"] == "merged":
                unit_folder = (
                    unit["path"].rsplit("/", 1)[0] if "/" in unit["path"] else ""
                )
                # str ops only: the workflow sandbox restricts os.path
                folder_taken.setdefault(unit_folder, set()).add(
                    unit["path"].rsplit("/", 1)[-1]
                )

        def stem_of(unit: dict[str, Any]) -> str:
            """File stem (name without .pdf) of the unit's first source file.

            Args:
                unit (dict[str, Any]): The unit dict with its source files.

            Returns:
                str: The stem of the first source file name.
            """
            name = str(unit["files"][0]["name"])
            return name[: -len(".pdf")] if name.lower().endswith(".pdf") else name

        def unique_target(taken: set[str], current: str, base: str) -> str:
            """unique_filename for `base`, ignoring the file's own current name (idempotent re-runs).

            Args:
                taken (set[str]): The taken file names of the folder.
                current (str): The file's own current name (ignored).
                base (str): The desired base name.

            Returns:
                str: The collision-free target file name.
            """
            taken.discard(current)
            target = unique_filename(base, taken)
            taken.add(target)
            return target

        for index, unit in enumerate(units):
            names = [f["name"] for f in unit["files"]]
            stem = stem_of(unit)
            unit_folder = unit["path"].rsplit("/", 1)[0] if "/" in unit["path"] else ""
            taken = folder_taken.setdefault(unit_folder, set())
            base = (
                merged_processed_name(stem)
                if unit["kind"] == "merged"
                else processed_name(stem)
            )
            split_result = split_results[index] if index < len(split_results) else None
            if split_result is not None and split_result.get("action") in (
                "split",
                "planned",
            ):
                # The split child names its parts deterministically
                # ("<stem>_<start>-<end>.pdf") - computed here from the
                # plan, so the rename does not depend on the child result payload.
                split_at = list(split_result.get("plan", {}).get("split_at") or [])
                page_count = int(unit.get("page_count") or 0)
                try:
                    ranges = part_ranges(page_count, split_at)
                except ValueError:
                    ranges = []
                part_paths = [
                    f"{unit_folder}/{pages_part_name(stem, start, end, page_count)}"
                    for start, end in ranges
                ] or [
                    f"{unit_folder}/{stem}_part_{i + 1}.pdf"
                    for i in range(len(split_at) + 1)
                ]
                if part_paths:
                    moves = []
                    for part_path in part_paths:
                        current = part_path.rsplit("/", 1)[-1]
                        target_name = unique_target(taken, current, base)
                        moves.append((part_path, f"{unit_folder}/{target_name}"))
                    action = "renamed_parts" if input.apply_changes else "planned_parts"
                    if input.apply_changes:
                        for from_path, to_path in moves:
                            if from_path != to_path:
                                await rename_scan_file(from_path, to_path, connector)
                    actions.append(
                        {
                            "step": "name",
                            "files": names,
                            "action": action,
                            "from": [m[0] for m in moves],
                            "to": [m[1] for m in moves],
                        }
                    )
                else:
                    # dry run on a not-yet-created merged file: the split is only
                    # planned, no parts exist yet - report the planned part count
                    planned_count = (
                        len(split_result.get("plan", {}).get("split_at") or []) + 1
                    )
                    actions.append(
                        {
                            "step": "name",
                            "files": names,
                            "action": "planned_parts",
                            "path": unit["path"],
                            "parts_planned": planned_count,
                        }
                    )
                continue
            current = unit["path"].rsplit("/", 1)[-1]
            target_name = unique_target(taken, current, base)
            target_path = f"{unit_folder}/{target_name}"
            if not input.apply_changes:
                actions.append(
                    {
                        "step": "name",
                        "files": names,
                        "action": "planned",
                        "from": unit["path"],
                        "to": target_path,
                    }
                )
                continue
            if unit["path"] != target_path:
                await rename_scan_file(unit["path"], target_path, connector)
            actions.append(
                {
                    "step": "name",
                    "files": names,
                    "action": "renamed",
                    "from": unit["path"],
                    "to": target_path,
                }
            )

        return {
            "target": raw_target,
            "kind": run_kind,
            "applied": input.apply_changes,
            "actions": actions,
        }
