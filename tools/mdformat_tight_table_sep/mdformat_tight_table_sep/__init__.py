# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""mdformat parser extension: render tables in the compact form (EG-DOC-31).

mdformat-gfm pads table cells so the pipes align, which puts spaces around the
dashes of the separator row (`| --- |`) and aligns data rows to a common column
width. EG-DOC-31 requires the compact form: separator cells collapse to three
dashes without spaces (alignment colons preserved) and data rows shrink to
exactly the necessary width, so adding a row with long content does not reflow
the other rows. This plugin post-processes every rendered table accordingly, so
the deterministic formatter output uses the compact form and `mdformat --check`
enforces it as a blocking gate. The form matches the adopted EG compactor
.github/workflows/tools/compact_tables.py; tables inside fenced code blocks are
literal and never reach this postprocessor.
"""

import re
from collections.abc import Mapping
from typing import Any

_DELIMITER_LINE = re.compile(r"^\|[\s:\-|]+\|$")

RENDERERS: Mapping[str, Any] = {}


def _compact_separator_cell(cell: str) -> str | None:
    """Collapse one separator cell to three dashes, keeping alignment colons.

    Args:
        cell (str): One separator cell including surrounding whitespace.

    Returns:
        str | None: The compact cell, or None when the cell is not a
        dash-only separator cell.
    """
    stripped = cell.strip()
    left = stripped.startswith(":")
    right = stripped.endswith(":")
    core = stripped.strip(":").strip()
    if not core or set(core) != {"-"}:
        return None
    return (":" if left else "") + "---" + (":" if right else "")


def _compact_table(text: str, node: Any, context: Any) -> str:
    """Compact every row of one rendered table to the EG-DOC-31 compact form.

    Args:
        text (str): The rendered markdown text of one table.
        node (Any): The markdown-it node (unused).
        context (Any): The markdown-it rendering context (unused).

    Returns:
        str: The text with separator and data rows in compact form.
    """
    compacted = []
    for line in text.split("\n"):
        if _DELIMITER_LINE.match(line):
            separator_cells = []
            for cell in line.strip("|").split("|"):
                compacted_cell = _compact_separator_cell(cell)
                if compacted_cell is None:
                    break
                separator_cells.append(compacted_cell)
            else:
                compacted.append("|" + "|".join(separator_cells) + "|")
                continue
        if line.startswith("|") and line.endswith("|"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            compacted.append("| " + " | ".join(cells) + " |")
            continue
        compacted.append(line)
    return "\n".join(compacted)


def update_mdit(mdit: Any) -> None:
    """No parser changes; the tables plugin (mdformat-gfm) provides the table token.

    Args:
        mdit (Any): The mdformat parser instance (unused).
    """


POSTPROCESSORS: Mapping[str, Any] = {"table": _compact_table}
