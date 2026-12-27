# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Resizing of a PDF's pages to a target frame and scale mode (pdf-resize).

Start input:

- target_path: path of exactly one PDF file in Nextcloud (deliberately no
  folder mode, KISS - a single file only)
- target_size: one of {A3, A4, A5, Letter} or "custom"; with "custom" the
  required width_mm / height_mm (positive numbers, one decimal max) define the
  page size. Any other value is rejected by the schema with a clear error.
- orientation: "auto" (default) applies the target size in the orientation of
  each page (effective visible size, MediaBox under consideration of /Rotate);
  "portrait" / "landscape" force the frame orientation in view coordinates
  regardless of the page. With "custom" the orientation is implicit and the
  parameter is ignored.
- width_mm / height_mm: custom frame size in mm (only for target_size "custom")
- scale (default "none") controls how the content reacts to the new frame:
  - "none": content stays untouched in size, centered on the new frame
    (symmetric margins, minimal offset); content extending beyond the frame
    stays physically in the file and is only cut off in presentation
  - "shrink": shrink just enough (factor <= 1), only when the content would
    overflow the frame; if it already fits, nothing is scaled
  - "fit": scale in both directions until the content fills the frame in one
    dimension (factor may be > 1); for sqrt(2) pairs (A3 <-> A4 <-> A5) the fit
    is exact with no margin
  - all modes scale proportionally with one uniform factor per page; distortion
    is never applied
- keep_original (default false): replace in place, Nextcloud file versioning
  keeps the pre-resize state; true parks the original under
  .originals/pdf-resize/<name> before replacing
- apply_changes: dry run reads and checks everything, writes nothing, and
  reports action "planned" with the per-page preview
- connector: name of the file connector from FILE_CONNECTORS_NEXTCLOUD_MCP (empty = default);
  with several active Nextcloud connectors the caller selects the target connector

The operation sets MediaBox and CropBox of every page to the target frame and
applies one uniform transformation matrix per page, so text layers and OCR
results survive in every mode (no re-rastering; embedded images keep their full
pixel data). The operation is reversible in every mode by resizing to the
original size (within floating-point rounding). Standard input limits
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
    RESIZE_ORIENTATIONS,
    RESIZE_SCALE_MODES,
    RESIZE_TARGET_SIZES,
    ensure_folder,
    file_client,
    file_connectors,
    http_get,
    http_put,
    list_names,
    nc_call,
    originals_dir,
    pick_url,
    resize_pdf_bounded,
    unique_filename,
)

# activity heartbeat timeout: a lost task is noticed within ~2x this and retried
HEARTBEAT_TIMEOUT = timedelta(seconds=120)
logger = logging.getLogger("worker.pdf_resize")


def _one_of(value: str, allowed: tuple[str, ...], field: str) -> str:
    """Normalizes a case-insensitive enum input to its canonical spelling.

    Args:
        value (str): Raw input value.
        allowed (tuple[str, ...]): The canonical allowed values.
        field (str): Field name for the error message.

    Returns:
        str: The canonical spelling of the value.

    Raises:
        ValueError: When the value matches none of the allowed values; the
            message lists them.
    """
    for name in allowed:
        if value.strip().lower() == name.lower():
            return name
    raise ValueError(f"{field} must be one of {', '.join(allowed)}; got {value!r}")


class PdfResizeInput(pydantic.BaseModel):
    """Start input of the pdf-resize workflow; the fields are explained in the module docstring.

    Attributes:
        target_path (str): The PDF to resize (must end in .pdf).
        target_size (str): Target page size: A3, A4, A5, Letter or custom (case
            insensitive); any other value is rejected by the schema. With
            custom, width_mm/height_mm define the frame.
        orientation (str): auto (default; target size in the page's own
            orientation), portrait or landscape (forced frame orientation in
            view coordinates). Ignored for target_size custom.
        width_mm (float): Custom frame width in mm (required, positive, one
            decimal max when target_size is custom; ignored otherwise).
        height_mm (float): Custom frame height in mm (same rules as width_mm).
        scale (str): none (default; content untouched, centered), shrink
            (shrink just enough to fit, factor <= 1) or fit (fill the frame in
            one dimension, factor may be > 1).
        keep_original (bool): Opt-in backup (default false): false replaces in
            place (Nextcloud file versioning keeps the pre-resize state); true
            parks the original under .originals/pdf-resize/<name> before
            replacing.
        apply_changes (bool): False = dry run (action "planned" with the
            per-page preview, nothing written).
        connector (str): File connector name (empty = default).
    """

    target_path: str
    target_size: str = pydantic.Field(
        default="A4",
        description=(
            "Target page size: A3, A4 (default), A5, Letter or custom (case "
            "insensitive); any other value is rejected. With custom, width_mm "
            "and height_mm define the frame."
        ),
    )
    orientation: str = pydantic.Field(
        default="auto",
        description=(
            'Frame orientation: "auto" (default) applies the target size in the '
            'orientation of each page; "portrait" / "landscape" force the frame '
            "orientation in view coordinates. Ignored for target_size custom."
        ),
    )
    width_mm: float = pydantic.Field(
        default=0.0,
        description=(
            "Custom frame width in mm; required positive number with at most one "
            "decimal when target_size is custom, ignored otherwise."
        ),
    )
    height_mm: float = pydantic.Field(
        default=0.0,
        description=(
            "Custom frame height in mm; required positive number with at most "
            "one decimal when target_size is custom, ignored otherwise."
        ),
    )
    scale: str = pydantic.Field(
        default="none",
        description=(
            'Scale mode: "none" (default) leaves the content untouched in size '
            'and centers it on the new frame; "shrink" shrinks just enough to '
            'fit (factor <= 1, only on overflow); "fit" scales until the content '
            "fills the frame in one dimension (factor may be > 1)."
        ),
    )
    keep_original: bool = pydantic.Field(
        default=False,
        description=(
            "Opt-in backup (default false): with false the resized file "
            "replaces the original in place (Nextcloud file versioning keeps "
            "the pre-resize state); with true the original is parked under "
            ".originals/pdf-resize/<name> before replacing."
        ),
    )
    apply_changes: bool = True
    connector: str = ""

    @pydantic.field_validator("target_size")
    @classmethod
    def _validate_target_size(cls, value: str) -> str:
        """Validate the target_size field value.

        Args:
            value (str): The submitted value.

        Returns:
            str: The validated value.
        """
        return _one_of(value, RESIZE_TARGET_SIZES, "target_size")

    @pydantic.field_validator("orientation")
    @classmethod
    def _validate_orientation(cls, value: str) -> str:
        """Validate the orientation field value.

        Args:
            value (str): The submitted value.

        Returns:
            str: The validated value.
        """
        return _one_of(value, RESIZE_ORIENTATIONS, "orientation")

    @pydantic.field_validator("scale")
    @classmethod
    def _validate_scale(cls, value: str) -> str:
        """Validate the scale field value.

        Args:
            value (str): The submitted value.

        Returns:
            str: The validated value.
        """
        return _one_of(value, RESIZE_SCALE_MODES, "scale")

    @pydantic.model_validator(mode="after")
    def _validate_custom_size(self) -> PdfResizeInput:
        """Validate custom dimensions when target_size is custom.

        Returns:
            PdfResizeInput: The validated input instance.

        Raises:
            ValueError: When a custom dimension is not positive.
        """
        if self.target_size == "custom":
            for field, value in (
                ("width_mm", self.width_mm),
                ("height_mm", self.height_mm),
            ):
                if value <= 0:
                    raise ValueError(
                        f"{field} must be a positive number for "
                        f"target_size=custom; got {value}"
                    )
                if abs(value * 10 - round(value * 10)) > 1e-9:
                    raise ValueError(
                        f"{field} must have at most one decimal for "
                        f"target_size=custom; got {value}"
                    )
        return self


@workflows.activity(
    name="resize-file",
    start_to_close_timeout=timedelta(minutes=45),
    heartbeat_timeout=HEARTBEAT_TIMEOUT,
    retry_policy_max_attempts=2,
)
async def resize_file(
    target_path: str,
    target_size: str,
    orientation: str,
    width_mm: float,
    height_mm: float,
    scale: str,
    apply_changes: bool,
    keep_original: bool = False,
    connector: str = "",
) -> dict[str, Any]:
    """Resizes the PDF to the target frame and writes it back (or plans).

    Args:
        target_path (str): PDF path in Nextcloud.
        target_size (str): One of RESIZE_TARGET_SIZES; "custom" uses
            width_mm/height_mm.
        orientation (str): One of RESIZE_ORIENTATIONS.
        width_mm (float): Custom frame width in mm (only for target_size
            "custom").
        height_mm (float): Custom frame height in mm (only for target_size
            "custom").
        scale (str): One of RESIZE_SCALE_MODES.
        apply_changes (bool): False = dry run (action "planned" with the
            per-page preview, nothing written).
        keep_original (bool): Park the original under .originals/pdf-resize/
            before replacing; with false (default) replace in place.
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: The uniform run report: target, kind "file", applied,
        actions (exactly one entry with path, action (resized | planned |
        error), target_size, orientation, scale, pages, page_details (per page
        size_before / size_after / offset in mm and scale_factor for
        shrink/fit) and original (backup path when keep_original)).
    """
    nc = file_client(connector)
    base_name = os.path.basename(target_path)
    parent = os.path.dirname(target_path)

    def report(action: str, **extra: Any) -> dict[str, Any]:
        """Build the report entry for one resize action.

        Args:
            action (str): The action name.
            **extra (Any): Additional report fields.

        Returns:
            dict[str, Any]: The report entry.
        """
        entry: dict[str, Any] = {
            "path": target_path,
            "action": action,
            "target_size": target_size,
            "orientation": orientation,
            "scale": scale,
            **extra,
        }
        return {
            "target": target_path,
            "kind": "file",
            "applied": action == "resized",
            "actions": [entry],
        }

    workdir = tempfile.mkdtemp(prefix="resize-")
    try:
        logger.info(
            "resize start: %s (target_size=%s orientation=%s scale=%s)",
            base_name,
            target_size,
            orientation,
            scale,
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

        out_path = os.path.join(workdir, "resized.pdf")
        try:
            page_details = await resize_pdf_bounded(
                local, out_path, target_size, orientation, width_mm, height_mm, scale
            )
        # EG-COD-40 trust boundary: PDF helper raises no closed error set; activity must not raise (issues #276, #299)
        except Exception as exc:  # noqa: BLE001
            return report("error", error=f"resizing failed: {exc}")
        pages = len(page_details)

        if not apply_changes:
            logger.info(
                "resize planned: %s -> %s (%d pages)", base_name, target_size, pages
            )
            return report("planned", pages=pages, page_details=page_details)

        size_after = os.path.getsize(out_path)
        moved_to: str | None = None
        if keep_original:
            originals_root = originals_dir(parent, "pdf-resize")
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
            # keeps the pre-resize state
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
            "resize done: %s -> %s (%d pages, original to %s)",
            base_name,
            target_size,
            pages,
            moved_to or "(replaced in place)",
        )
        return report(
            "resized",
            pages=pages,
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
    "display_name": "PDF: Resize",
    "description": (
        "Resizes every page of a single PDF to a target frame "
        "(A3/A4/A5/Letter/custom) and scales the content per mode "
        "(none/shrink/fit)."
    ),
}


@workflows.workflow.define(
    name="pdf-resize",
    on_behalf_of=True,
    execution_timeout=timedelta(hours=1),
)
@uses_connectors(*file_connectors.values())
class PdfResizeWorkflow:
    """Resize a single PDF's page frame to a target size (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: PdfResizeInput) -> dict[str, Any]:
        """Validates the target and connector, then resizes the file.

        Args:
            input (PdfResizeInput): The start input (target, target
                size/orientation/scale, switches, connector).

        Returns:
            dict[str, Any]: The uniform run report dict (same shape as the
            resize_file report); action "error" carries a credential-free
            message when the run aborts early.
        """

        def _abort(error: str) -> dict[str, Any]:
            """Build the abort result for a failed resize.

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

        return await resize_file(
            input.target_path,
            input.target_size,
            input.orientation,
            input.width_mm,
            input.height_mm,
            input.scale,
            input.apply_changes,
            input.keep_original,
            connector,
        )
