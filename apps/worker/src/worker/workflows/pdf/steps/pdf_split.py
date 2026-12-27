# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Splitting of a PDF into parts (pdf-split).

Start input:

- target_path: path of exactly one PDF file in Nextcloud
- split_at: page numbers (1-based) AFTER which to split, e.g. [2, 4]
  yields parts 1-2, 3-4, 5-8 for 8 pages. Without split_at the
  LLM plans split points from the OCR texts (AI mode).
  An explicit split_at always wins over the plan.
- plan_splits (default true): AI planning of the split points. With false and
  no split_at the run aborts with an error message.
- titles: optional explicit labels per part (count must match the number of
  parts); without titles the parts get deterministic names.
- model: LLM for the planning (default mistral-small-latest)
- apply_changes: dry run reads and checks everything, writes nothing, and
  reports the planned parts with their exact page ranges ("parts[].pages")
- connector: name of the file connector from FILE_CONNECTORS_NEXTCLOUD_MCP (empty = default);
  with several active Nextcloud connectors the caller selects the target connector

Part names are deterministic: without explicit titles a part is called
"<stem>_<start>-<end>.pdf" with the page numbers zero-padded to 2 digits
(3 digits for PDFs with >= 100 pages), e.g. "Scan_01-05.pdf". Explicit
titles are called "<title>.pdf" (without the original stem prefix). No LLM
naming and no folder AGENTS.md anymore (issue #99 / #88). With
keep_original=true (opt-in) the original is stored with its full name under
.originals/pdf-split/; with the default false it moves to the folder's
.trashbin after a successful split (never deleted, collision suffix).

In AI mode (no split_at) the workflow answers with
action="clarification" (question plus proposal, nothing is written)
when the model is unsure or asks questions. action="no_split"
reports that everything is one coherent document. Otherwise the
proposed split points are applied.

The parts are created in the same folder as the original file. With
keep_original=true the original is moved as a backup to
"<folder>/.originals/pdf-split/<name>" (directly, no per-file subfolder: a
split has exactly one source file, so the workflow folder alone already
groups it). ".originals" is the uniform storage location for originals of all
workflows (one subfolder per workflow; pdf-duplex-merge adds one per
merge target). The workflow never overwrites anything: existing names get
counter suffixes, and no workflow ever deletes a file.

The workflow is started directly (Studio or chat) or called by
pdf-scanner-processor as a child workflow. Long activities send
heartbeats and are retried on worker restart.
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
    DEFAULT_FILE_CONNECTOR,
    FILE_CONNECTORS_NEXTCLOUD_MCP,
    MIN_NAMING_CONFIDENCE,
    ensure_folder,
    extract_texts_bounded,
    file_client,
    file_connectors,
    http_get,
    http_put,
    list_names,
    listing_entries,
    move_to_trashbin,
    nc_call,
    originals_dir,
    pages_part_name,
    part_ranges,
    pick_url,
    plan_split,
    sanitize_title,
    split_pdf_into_ranges,
    unique_filename,
)

# activity heartbeat timeout: a lost task is noticed within ~2x this and retried
HEARTBEAT_TIMEOUT = timedelta(seconds=120)
logger = logging.getLogger("worker.pdf_split")


class PdfSplitInput(pydantic.BaseModel):
    """Start input of the pdf-split workflow; the fields are explained in the module docstring.

    Attributes:
        target_path (str): The PDF to split (must end in .pdf).
        split_at (list[int] | None): Page numbers (1-based) AFTER which the
            PDF is cut; an explicit split_at always wins over AI planning.
            None = plan via LLM.
        plan_splits (bool): Allow AI planning when split_at is None (default
            true).
        titles (list[str] | None): Explicit part titles; must match the number
            of parts.
        model (str): Mistral chat model for planning.
        apply_changes (bool): False = dry run (report the page range of every
            part).
        keep_original (bool): Opt-in backup (default false): with false the
            original moves to the folder's .trashbin after the split (never
            deleted); with true it is moved to .originals/pdf-split/<name>.
        connector (str): File connector name (empty = default).
    """

    target_path: str
    split_at: list[int] | None = pydantic.Field(
        default=None,
        description=(
            "Page numbers (1-based) AFTER which the PDF is cut; the given page "
            "stays in the previous part. Example: [2, 4] on 8 pages yields "
            "parts 1-2, 3-4, 5-8. An explicit split_at always wins over AI "
            "planning. A dry run (apply_changes=false) reports the page range "
            "of every part before anything is written."
        ),
    )
    plan_splits: bool = True
    titles: list[str] | None = None
    model: str = "mistral-small-latest"
    apply_changes: bool = True
    keep_original: bool = False
    connector: str = ""


def resolve_plan(plan: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Evaluates an LLM plan proposal.

    Args:
        plan (dict[str, Any]): The plan dict from plan_split / parse_split_plan.

    Returns:
        tuple[str, dict[str, Any]]: Tuple (decision, details): "split" with
        {"split_at", "titles"} when the plan should be applied, "clarification"
        with the question and proposal when input is needed, or "no_split"
        when the document is coherent.
    """
    if plan.get("needs_input") or plan.get("confidence", 0.0) < MIN_NAMING_CONFIDENCE:
        details = {
            "question": plan.get("question") or "split not confident enough",
            "confidence": plan.get("confidence", 0.0),
            "proposal": {
                "split_at": plan.get("split_at", []),
                "titles": plan.get("titles", []),
            },
        }
        return "clarification", details
    if not plan.get("split_at"):
        return "no_split", {
            "titles": plan.get("titles", []),
            "confidence": plan.get("confidence", 0.0),
            "note": "everything is one coherent document",
        }
    return "split", {
        "split_at": plan["split_at"],
        "titles": plan.get("titles") or None,
    }


def part_filename(
    stem: str, start: int, end: int, page_count: int, title: str | None
) -> str:
    """Builds the file name of a part.

    Args:
        stem (str): Stem of the original file name.
        start (int): First page of the part (1-based).
        end (int): Last page of the part (1-based, inclusive).
        page_count (int): Total page count of the source PDF (padding width).
        title (str | None): Optional explicit part title; whitespace-only
            counts as missing.

    Returns:
        str: "<title>.pdf" (sanitized) when a title is given, otherwise the
        deterministic pages-based name from pages_part_name.
    """
    if title is not None and title.strip():
        # sanitize_title never returns an empty string (fallback "Document")
        return f"{sanitize_title(title)}.pdf"
    return pages_part_name(stem, start, end, page_count)


@workflows.activity(
    name="load-split-pages",
    start_to_close_timeout=timedelta(minutes=15),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def load_pages(target_path: str, connector: str = "") -> dict[str, Any]:
    """Loads the PDF and returns its texts and page count; writes nothing.

    Args:
        target_path (str): PDF path in Nextcloud.
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict with action ("loaded" | "error"), base_name, stem,
        parent, pages and page_count; on error additionally error.
    """
    nc = file_client(connector)
    base_name = os.path.basename(target_path)
    stem = (
        base_name[: -len(".pdf")] if base_name.lower().endswith(".pdf") else base_name
    )
    parent = os.path.dirname(target_path)
    workdir = tempfile.mkdtemp(prefix="load-")
    try:
        logger.info("loading %s", base_name)
        try:
            checkout = await nc_call(
                nc,
                "files_checkout",
                {"path": target_path, "confirm": True, "confirm_shared": True},
            )
            local = os.path.join(workdir, "original.pdf")
            await run_with_heartbeat(
                http_get,
                pick_url(checkout, "download_url", "downloadUrl"),
                local,
                detail={"phase": "download", "file": base_name},
            )
        # EG-COD-40 trust boundary: opaque connector/download failure must not raise; error flows on as structured result (issues #276, #299)
        except Exception as exc:  # noqa: BLE001
            return {"action": "error", "error": f"source file not loadable: {exc}"}
        try:
            pages, page_count = await extract_texts_bounded(local)
        # EG-COD-40 trust boundary: PDF helper raises no closed error set; activity must not raise (issues #276, #299)
        except Exception as exc:  # noqa: BLE001
            return {"action": "error", "error": f"PDF not readable: {exc}"}
        logger.info("loaded: %s (%d pages)", base_name, page_count)
        return {
            "action": "loaded",
            "base_name": base_name,
            "stem": stem,
            "parent": parent,
            "pages": pages,
            "page_count": page_count,
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@workflows.activity(
    name="split-file",
    start_to_close_timeout=timedelta(minutes=45),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def split_file(
    target_path: str,
    split_at: list[int],
    titles: list[str] | None,
    apply_changes: bool,
    keep_original: bool = False,
    connector: str = "",
) -> dict[str, Any]:
    """Splits the PDF at the given split points (activity split-file).

    Args:
        target_path (str): PDF path in Nextcloud.
        split_at (list[int]): Page numbers AFTER which to cut (validated via
            part_ranges).
        titles (list[str] | None): One title per part, or None (parts get the
            deterministic "<stem>_<start>-<end>.pdf" name).
        apply_changes (bool): False = dry run (action "planned" with the part
            list).
        keep_original (bool): Move the original to .originals/pdf-split/ after
            the split; with false (default) it moves to the folder's .trashbin.
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: The uniform run report: target, kind "file", applied,
        actions (exactly one entry with path, action (split | planned | error),
        pages, parts (per part: pages range, count, output) and original
        (backup path when keep_original)).
    """
    nc = file_client(connector)
    base_name = os.path.basename(target_path)
    stem = (
        base_name[: -len(".pdf")] if base_name.lower().endswith(".pdf") else base_name
    )
    parent = os.path.dirname(target_path)

    def report(action: str, **extra: Any) -> dict[str, Any]:
        """Build the report entry for one split action.

        Args:
            action (str): The action name.
            **extra (Any): Additional report fields.

        Returns:
            dict[str, Any]: The report entry.
        """
        entry: dict[str, Any] = {
            "path": target_path,
            "action": action,
            "parts": [],
            **extra,
        }
        return {
            "target": target_path,
            "kind": "file",
            "applied": action == "split",
            "actions": [entry],
        }

    workdir = tempfile.mkdtemp(prefix="split-")
    try:
        logger.info("split start: %s (split_at=%s)", base_name, split_at)
        try:
            checkout = await nc_call(
                nc,
                "files_checkout",
                {"path": target_path, "confirm": True, "confirm_shared": True},
            )
            local = os.path.join(workdir, "original.pdf")
            await run_with_heartbeat(
                http_get,
                pick_url(checkout, "download_url", "downloadUrl"),
                local,
                detail={"phase": "download", "file": base_name},
            )
        # EG-COD-40 trust boundary: opaque connector/download failure must not raise; error flows on as structured result (issues #276, #299)
        except Exception as exc:  # noqa: BLE001
            return report("error", error=f"source file not loadable: {exc}")

        try:
            _, page_count = await extract_texts_bounded(local)
        # EG-COD-40 trust boundary: PDF helper raises no closed error set; activity must not raise (issues #276, #299)
        except Exception as exc:  # noqa: BLE001
            return report("error", error=f"PDF not readable: {exc}")

        try:
            ranges = part_ranges(page_count, split_at)
        except ValueError as exc:
            return report("error", pages=page_count, error=str(exc))

        clean_titles: list[str] = []
        if titles is not None:
            clean_titles = [str(title) for title in titles]
            if len(clean_titles) != len(ranges):
                return report(
                    "error",
                    pages=page_count,
                    error=(
                        f"titles has {len(clean_titles)} entries, "
                        f"expected {len(ranges)} parts"
                    ),
                )

        listing = await nc_call(nc, "files_list", {"path": parent})
        taken = {
            cast("str", entry.get("name"))
            for entry in listing_entries(listing)
            if isinstance(entry, dict)
        }
        taken.discard(base_name)

        parts: list[dict[str, Any]] = []
        for number, (start, end) in enumerate(ranges, start=1):
            title = clean_titles[number - 1] if clean_titles else None
            part_name = unique_filename(
                part_filename(stem, start, end, page_count, title), taken
            )
            taken.add(part_name)
            parts.append(
                {
                    "pages": f"{start}-{end}",
                    "count": end - start + 1,
                    "output": f"{parent}/{part_name}",
                }
            )

        if not apply_changes:
            logger.info("split planned: %s -> %d parts", base_name, len(parts))
            return report("planned", pages=page_count, parts=parts)

        out_paths = [
            os.path.join(workdir, f"part-{number}.pdf")
            for number in range(1, len(parts) + 1)
        ]
        try:
            split_pdf_into_ranges(local, ranges, out_paths)
        # EG-COD-40 trust boundary: PDF helper raises no closed error set; activity must not raise (issues #276, #299)
        except Exception as exc:  # noqa: BLE001
            return report("error", error=f"splitting failed: {exc}")

        for part, out_path in zip(parts, out_paths):
            size = os.path.getsize(out_path)
            upload = await nc_call(
                nc,
                "files_upload",
                {
                    "path": part["output"],
                    "size": size,
                    "confirm": True,
                    "confirm_shared": True,
                },
            )
            await run_with_heartbeat(
                http_put,
                pick_url(upload, "upload_url", "uploadUrl"),
                out_path,
                detail={"phase": "upload", "file": os.path.basename(part["output"])},
            )

        moved_to: str | None = None
        if keep_original:
            originals_root = originals_dir(parent, "pdf-split")
            await ensure_folder(nc, originals_root)
            arch_names = await list_names(nc, originals_root)
            moved_to = f"{originals_root}/{unique_filename(base_name, arch_names)}"
            await nc_call(
                nc,
                "files_move",
                {
                    "from": target_path,
                    "to": moved_to,
                    "confirm": True,
                    "confirm_shared": True,
                },
            )
        else:
            # keep_original=false: the source moves to the trashbin after the
            # successful split, so source and parts never sit next to each
            # other (never deleted, collision suffix)
            moved_to = await move_to_trashbin(nc, target_path, parent)

        logger.info(
            "split done: %s -> %d parts, original to %s",
            base_name,
            len(parts),
            moved_to or "(kept in place)",
        )
        return report(
            "split",
            pages=page_count,
            parts=parts,
            original=moved_to if keep_original else None,
            trashed=None if keep_original else moved_to,
        )
    # EG-COD-40 trust boundary: opaque connector failure must not raise; error flows on as structured result (issues #276, #299)
    except Exception as exc:  # noqa: BLE001
        return report("error", error=f"connector operation failed: {exc}")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "PDF: Split",
    "description": "Splits a PDF at explicit page numbers into parts with deterministic names.",
}


@workflows.workflow.define(
    name="pdf-split",
    on_behalf_of=True,
    execution_timeout=timedelta(hours=1),
)
@uses_connectors(*file_connectors.values())
class PdfSplitWorkflow:
    """Split a PDF into parts, explicit or LLM-planned (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: PdfSplitInput) -> dict[str, Any]:
        """Loads the PDF, clarifies split points and titles, then splits.

        Args:
            input (PdfSplitInput): The start input (target, split_at/titles or
                AI planning, switches, connector).

        Returns:
            dict[str, Any]: The run report dict (same shape as the split_file
            report); action "clarification" carries the question back to the
            caller when the LLM is unsure, and nothing is written then.
        """

        def _abort(error: str) -> dict[str, Any]:
            """Build the abort result for a failed split.

            Args:
                error (str): The error message.

            Returns:
                dict[str, Any]: The abort result entry.
            """
            return {
                "target": input.target_path,
                "kind": "file",
                "applied": False,
                "actions": [
                    {"path": input.target_path, "action": "error", "error": error}
                ],
                "error": error,
            }

        if not input.target_path.lower().endswith(".pdf"):
            return _abort("target_path must point to a PDF file")

        connector = input.connector or DEFAULT_FILE_CONNECTOR
        if connector not in file_connectors:
            return _abort(
                f"unknown connector {input.connector!r}; available "
                f"(FILE_CONNECTORS_NEXTCLOUD_MCP): {FILE_CONNECTORS_NEXTCLOUD_MCP}"
            )

        loaded = await load_pages(input.target_path, connector)
        if loaded.get("action") != "loaded":
            return _abort(loaded.get("error", "source file not loadable"))

        page_count = loaded["page_count"]
        split_at = input.split_at
        titles = input.titles

        if split_at is None and not input.plan_splits:
            return _abort(
                "plan_splits is disabled, but no split points (split_at) were given"
            )

        if split_at is None:
            # AI mode: let the LLM plan split points (no titles, no folder rules -
            # part names are deterministic, issue #99/#88).
            plan = await plan_split(loaded["pages"], page_count, None, input.model)
            kind, details = resolve_plan(plan)
            if kind != "split":
                # Nothing was written, so applied=false here always,
                # regardless of the requested apply_changes.
                return {
                    "target": input.target_path,
                    "kind": "file",
                    "applied": False,
                    "actions": [
                        {
                            "path": input.target_path,
                            "action": kind,
                            "mode": "auto",
                            "pages": page_count,
                            "parts": [],
                            **details,
                        }
                    ],
                }
            split_at = details["split_at"]
            # discard the plan's titles: part names are deterministic
            titles = None

        return await split_file(
            input.target_path,
            split_at,
            titles,
            input.apply_changes,
            input.keep_original,
            connector,
        )
