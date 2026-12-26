# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Convert ODF presentations (ODP/OTP) to PDF with LibreOffice headless (odf-presentation-to-pdf).

target_path is either a single ODF presentation file (.odp/.otp, case insensitive)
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
The listing/conversion machinery is shared with the sibling converters in
common.py.

connector: name of the file connector from FILE_CONNECTORS_NEXTCLOUD_MCP (empty = default);
with several active Nextcloud connectors the caller selects the target connector.

Pages (#215) and converter purity (#216): identical to odf-text-to-pdf — every converted
file reports `pages`, the optional `expected_pages` input fails closed with
`page_count_mismatch` on a mismatch, no implicit substitutions, and the run report
carries the `errors` deviation list.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from mistralai import workflows
from mistralai.workflows.plugins.mistralai.connectors import uses_connectors

from worker.workflows.odf.steps.common import OdfConvertInput, run_conversion
from worker.workflows.util.pdf_ops import file_connectors


class OdfPresentationToPdfInput(OdfConvertInput):
    """Start input of the odf-presentation-to-pdf workflow (see OdfConvertInput)."""


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "ODF: Presentation to PDF",
    "description": "Converts an ODP/OTP presentation to PDF.",
}


@workflows.workflow.define(
    name="odf-presentation-to-pdf",
    on_behalf_of=True,
    execution_timeout=timedelta(hours=3),
)
@uses_connectors(*file_connectors.values())
class OdfPresentationToPdfWorkflow:
    """Convert ODF presentation files (ODP/OTP) of one file or a folder to PDF (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: OdfPresentationToPdfInput) -> dict[str, Any]:
        """Converts the ODF presentation targets of the input (shared runner in common.py).

        Args:
            input (OdfPresentationToPdfInput): The start input (target, switches, connector).

        Returns:
            dict[str, Any]: The run report dict: target, kind, applied, actions[] and an
            optional note (see run_conversion).
        """
        return await run_conversion(
            input.target_path,
            input.recursive,
            input.apply_changes,
            input.connector,
            "presentation",
            input.substitute_missing_fonts,
            input.replace_missing_glyphs,
            input.expected_pages,
        )
