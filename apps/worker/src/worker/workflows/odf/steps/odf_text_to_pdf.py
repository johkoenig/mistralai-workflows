# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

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
The listing/conversion machinery is shared with the sibling converters in
common.py.

connector: name of the file connector from FILE_CONNECTORS_NEXTCLOUD_MCP (empty = default);
with several active Nextcloud connectors the caller selects the target connector.

Fonts (#197): requested font names are checked against the installed inventory before
conversion; missing fonts fail the file with the missing-font list unless the caller
passes a strictly validated substitute_missing_fonts map, which is applied to a working
copy only (the source stays untouched) and reported in the per-file substitutions list.

Glyphs (#214): after font resolution every non-trivial character is checked for glyph
coverage in its effective font; characters without a glyph fail the file with the
missing-glyph list unless the caller passes a strictly validated replace_missing_glyphs
map, applied to the working copy only and reported in the per-file glyph_substitutions list.

Pages (#215): every converted file reports its PDF page count as `pages`; the optional
input `expected_pages` (positive int, or basename -> int map in folder mode) asserts the
count and fails the file closed with `error_kind` `page_count_mismatch` on a mismatch.

Converter purity (#216): strict in/out conversion only — no hardcoded substitution tables,
substitutions exclusively via the caller-provided input maps, fail closed on any
deviation (missing font, missing glyph, page-count mismatch); the run report carries an
`errors` list aggregating all per-file deviations (empty = faithful conversion).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from mistralai import workflows
from mistralai.workflows.plugins.mistralai.connectors import uses_connectors

from worker.workflows.odf.steps.common import (
    OdfConvertInput,
    run_conversion,
)
from worker.workflows.util.pdf_ops import file_connectors


class OdfTextToPdfInput(OdfConvertInput):
    """Start input of the odf-text-to-pdf workflow (see OdfConvertInput)."""


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "ODF: Text to PDF",
    "description": "Converts an ODT/OTT text document to PDF.",
}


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
        """Converts the ODF text targets of the input (shared runner in common.py).

        Args:
            input (OdfTextToPdfInput): The start input (target, switches, connector).

        Returns:
            dict[str, Any]: The run report dict: target, kind, applied, actions[] and an
            optional note (see run_conversion).
        """
        return await run_conversion(
            input.target_path,
            input.recursive,
            input.apply_changes,
            input.connector,
            "text",
            input.substitute_missing_fonts,
            input.replace_missing_glyphs,
            input.expected_pages,
        )
