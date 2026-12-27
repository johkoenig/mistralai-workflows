# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Rotation of all or selected pages of a PDF by 90, 180 or 270 degrees (pdf-rotate).

Start input:

- target_path: path of exactly one PDF file in Nextcloud (deliberately no
  folder mode, KISS - a single file only)
- pages: optional list of 1-based page numbers (consistent with split_at and
  start_page/end_page counting). Omitted or empty = all pages. Out-of-range
  page numbers are a hard error, never a silent no-op.
- rotation: integer from the closed set {-90, 90, 180, 270}. The value is
  added to the existing per-page /Rotate value, modulo 360
  (((existing + rotation) % 360 + 360) % 360), so the PDF dictionary always
  keeps the canonical positive range 0 to 270. -90 is the accepted alias for
  270 (rotate left). Any other value (0, 45, -180, ...) is rejected by the
  schema with a clear error.
- keep_original (default false): replace in place, Nextcloud file versioning
  keeps the pre-rotation state; true parks the original under
  .originals/pdf-rotate/<name> before replacing
- apply_changes: dry run reads and checks everything, writes nothing, and
  reports action "planned" with the resulting rotation per page
- connector: name of the file connector from FILE_CONNECTORS_NEXTCLOUD_MCP (empty = default);
  with several active Nextcloud connectors the caller selects the target connector

Rotation is metadata-only (/Rotate): content streams, the text layer and OCR
results stay untouched, so the operation is fully reversible by applying the
inverse rotation (90 <-> 270, 180 <-> 180). Standard input limits
(MAX_DOWNLOAD_BYTES, MAX_PAGES, PDF_PARSE_TIMEOUT_S) apply.

The workflow is started directly (Studio or chat).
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

from worker.workflows.util.ocr import run_with_heartbeat
from worker.workflows.util.pdf_ops import (
    DEFAULT_FILE_CONNECTOR,
    FILE_CONNECTORS_NEXTCLOUD_MCP,
    ROTATION_VALUES,
    ensure_folder,
    file_client,
    file_connectors,
    http_get,
    http_put,
    list_names,
    nc_call,
    originals_dir,
    pick_url,
    rotate_pdf_bounded,
    unique_filename,
)

# activity heartbeat timeout: a lost task is noticed within ~2x this and retried
HEARTBEAT_TIMEOUT = timedelta(seconds=120)
logger = logging.getLogger("worker.pdf_rotate")


class PdfRotateInput(pydantic.BaseModel):
    """Start input of the pdf-rotate workflow; the fields are explained in the module docstring.

    Attributes:
        target_path (str): The PDF to rotate (must end in .pdf).
        pages (list[int]): 1-based page numbers to rotate; empty (default) =
            all pages. Out-of-range page numbers are a hard error.
        rotation (int): One of -90, 90, 180, 270 (default 90); -90 is the alias
            for 270 (rotate left). Any other value is rejected by the schema.
        keep_original (bool): Opt-in backup (default false): false replaces in
            place (Nextcloud file versioning keeps the pre-rotation state);
            true parks the original under .originals/pdf-rotate/<name> before
            replacing.
        apply_changes (bool): False = dry run (action "planned" with the
            per-page preview, nothing written).
        connector (str): File connector name (empty = default).
    """

    target_path: str
    pages: list[int] = pydantic.Field(
        default_factory=list,
        description=(
            "1-based page numbers to rotate; omitted or empty = all pages. "
            "Out-of-range page numbers are a hard error, never a silent no-op."
        ),
    )
    rotation: int = pydantic.Field(
        default=90,
        description=(
            "Rotation in degrees from the closed set {-90, 90, 180, 270} "
            "(default 90); -90 is the alias for 270 (rotate left). Any other "
            "value is rejected."
        ),
    )
    keep_original: bool = pydantic.Field(
        default=False,
        description=(
            "Opt-in backup (default false): with false the rotated file "
            "replaces the original in place (Nextcloud file versioning keeps "
            "the pre-rotation state); with true the original is parked under "
            ".originals/pdf-rotate/<name> before replacing."
        ),
    )
    apply_changes: bool = True
    connector: str = ""

    @pydantic.field_validator("rotation")
    @classmethod
    def _validate_rotation(cls, value: int) -> int:
        """Validate the rotation field value.

        Args:
            value (int): The submitted value.

        Returns:
            int: The validated value.

        Raises:
            ValueError: When the value is not one of the allowed rotations.
        """
        if value not in ROTATION_VALUES:
            raise ValueError(
                f"rotation must be one of {', '.join(str(v) for v in ROTATION_VALUES)}; "
                f"got {value}"
            )
        return value


@workflows.activity(
    name="rotate-file",
    start_to_close_timeout=timedelta(minutes=45),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def rotate_file(
    target_path: str,
    pages: list[int],
    rotation: int,
    apply_changes: bool,
    keep_original: bool = False,
    connector: str = "",
) -> dict[str, Any]:
    """Rotates the selected pages of the PDF and writes it back (or plans).

    Args:
        target_path (str): PDF path in Nextcloud.
        pages (list[int]): 1-based page numbers to rotate; empty = all pages.
        rotation (int): One of ROTATION_VALUES (-90, 90, 180, 270).
        apply_changes (bool): False = dry run (action "planned" with the
            per-page preview, nothing written).
        keep_original (bool): Park the original under .originals/pdf-rotate/
            before replacing; with false (default) replace in place.
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: The uniform run report: target, kind "file", applied,
        actions (exactly one entry with path, action (rotated | planned |
        error), pages (the selected list or "all"), rotation, per-page
        page_details with rotate_before / rotate_after and original (backup
        path when keep_original)).
    """
    nc = file_client(connector)
    base_name = os.path.basename(target_path)
    parent = os.path.dirname(target_path)
    pages_label: list[int] | str = pages if pages else "all"

    def report(action: str, **extra: Any) -> dict[str, Any]:
        """Build the report entry for one rotate action.

        Args:
            action (str): The action name.
            **extra (Any): Additional report fields.

        Returns:
            dict[str, Any]: The report entry.
        """
        entry: dict[str, Any] = {
            "path": target_path,
            "action": action,
            "pages": pages_label,
            "rotation": rotation,
            **extra,
        }
        return {
            "target": target_path,
            "kind": "file",
            "applied": action == "rotated",
            "actions": [entry],
        }

    workdir = tempfile.mkdtemp(prefix="rotate-")
    try:
        logger.info(
            "rotate start: %s (pages=%s rotation=%s)",
            base_name,
            pages_label,
            rotation,
        )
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

        out_path = os.path.join(workdir, "rotated.pdf")
        try:
            page_details = await rotate_pdf_bounded(local, out_path, pages, rotation)
        # EG-COD-40 trust boundary: PDF helper raises no closed error set; activity must not raise (issues #276, #299)
        except Exception as exc:  # noqa: BLE001
            return report("error", error=f"rotation failed: {exc}")
        page_count = len(page_details)

        if not apply_changes:
            logger.info(
                "rotate planned: %s (%d pages, rotation=%s)",
                base_name,
                page_count,
                rotation,
            )
            return report("planned", pages_count=page_count, page_details=page_details)

        size_after = os.path.getsize(out_path)
        moved_to: str | None = None
        if keep_original:
            originals_root = originals_dir(parent, "pdf-rotate")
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
            upload = await nc_call(
                nc,
                "files_upload",
                {
                    "path": target_path,
                    "size": size_after,
                    "confirm": True,
                    "confirm_shared": True,
                },
            )
            await run_with_heartbeat(
                http_put,
                pick_url(upload, "upload_url", "uploadUrl"),
                out_path,
                detail={"phase": "upload", "file": base_name},
            )
        else:
            # keep_original=false: replace in place; Nextcloud file versioning
            # keeps the pre-rotation state
            replacement = await nc_call(
                nc,
                "files_checkout",
                {"path": target_path, "confirm": True, "confirm_shared": True},
            )
            await run_with_heartbeat(
                http_put,
                pick_url(replacement, "upload_url", "uploadUrl"),
                out_path,
                detail={"phase": "upload", "file": base_name},
            )

        logger.info(
            "rotate done: %s (%d pages, rotation=%s, original to %s)",
            base_name,
            page_count,
            rotation,
            moved_to or "(replaced in place)",
        )
        return report(
            "rotated",
            pages_count=page_count,
            page_details=page_details,
            original=moved_to,
        )
    # EG-COD-40 trust boundary: opaque connector failure must not raise; error flows on as structured result (issues #276, #299)
    except Exception as exc:  # noqa: BLE001
        return report("error", error=f"connector operation failed: {exc}")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "PDF: Rotate",
    "description": (
        "Rotates all or selected pages of a single PDF by -90/90/180/270 "
        "degrees (metadata-only /Rotate, fully reversible)."
    ),
}


@workflows.workflow.define(
    name="pdf-rotate",
    on_behalf_of=True,
    execution_timeout=timedelta(hours=1),
)
@uses_connectors(*file_connectors.values())
class PdfRotateWorkflow:
    """Rotate all or selected pages of a single PDF (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: PdfRotateInput) -> dict[str, Any]:
        """Validates the target and connector, then rotates the file.

        Args:
            input (PdfRotateInput): The start input (target, pages/rotation,
                switches, connector).

        Returns:
            dict[str, Any]: The uniform run report dict (same shape as the
            rotate_file report); action "error" carries a credential-free
            message when the run aborts early.
        """

        def _abort(error: str) -> dict[str, Any]:
            """Build the abort result for a failed rotation.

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

        return await rotate_file(
            input.target_path,
            input.pages,
            input.rotation,
            input.apply_changes,
            input.keep_original,
            connector,
        )
