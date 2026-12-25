# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors
"""Compact Markdown tables after mdformat (EG-DOC-31).

Stock mdformat-gfm pads separator cells (`| --- |`) and aligns data rows to a
common column width. EG-DOC-31 requires the compact form: separator rows
without spaces (`|---|`) and data rows only as long as necessary, so adding a
row with long content does not reflow the other rows. Run after mdformat; the
CI job fails on any diff, so the compact form is the canonical committed form.

Cells are split on `|`; cells containing escaped pipes do not occur in this
repository's documents and are not supported.
"""

import re
import sys

SEPARATOR = re.compile(r"^\|[-: |]+\|$")
TABLE_ROW = re.compile(r"^\|.*\|$")


def compact_separator(body: str) -> str:
    """Collapse each separator cell to three dashes, keeping alignment colons.

    Args:
        body (str): Separator row to compact, without the trailing newline.

    Returns:
        str: Compacted separator row, or the unchanged body when a cell is not a dash-only separator cell.
    """
    cells = []
    for cell in body.strip("|").split("|"):
        stripped = cell.strip()
        left = stripped.startswith(":")
        right = stripped.endswith(":")
        core = stripped.strip(":").strip()
        if not core or set(core) != {"-"}:
            return body
        cells.append((":" if left else "") + "---" + (":" if right else ""))
    return "|" + "|".join(cells) + "|"


def compact(line: str) -> str:
    """Return the compact form of one table line; other lines pass through.

    Args:
        line (str): One line of the processed file, including its line ending.

    Returns:
        str: The compacted line, or the original line when it is not a table row.
    """
    ending = "\n" if line.endswith("\n") else ""
    body = line[: -len(ending)] if ending else line
    if SEPARATOR.match(body):
        return compact_separator(body) + ending
    if TABLE_ROW.match(body):
        cells = [cell.strip() for cell in body.strip("|").split("|")]
        return "| " + " | ".join(cells) + " |" + ending
    return line


def main() -> int:
    """Compact the tables of every file passed as argument, in place.

    Returns:
        int: Always 0; unreadable files raise an exception instead of an exit code.
    """
    for path in sys.argv[1:]:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines(keepends=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.writelines(compact(line) for line in lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
