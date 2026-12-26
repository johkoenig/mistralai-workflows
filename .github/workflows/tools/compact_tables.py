# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Compact Markdown tables after mdformat (EG-DOC-31).

Stock mdformat-gfm pads separator cells (`| --- |`) and aligns data rows to a
common column width. EG-DOC-31 requires the compact form: separator rows
without spaces (`|---|`) and data rows only as long as necessary, so adding a
row with long content does not reflow the other rows. Run after mdformat; the
CI job fails on any diff, so the compact form is the canonical committed form.

Tables inside fenced code blocks are literal examples and keep their authored
form: the compactor never rewrites them, so good/bad examples such as the
aligned bad table in EG-DOC-31 survive every gate run.

Cells are split on `|`; cells containing escaped pipes do not occur in this
repository's documents and are not supported.
"""

import re
import sys

SEPARATOR = re.compile(r"^\|[-: |]+\|$")
TABLE_ROW = re.compile(r"^\|.*\|$")
OPENING_FENCE = re.compile(r"^ {0,3}(?P<marker>`{3,}|~{3,})")
CLOSING_FENCE = re.compile(r"^ {0,3}(?P<marker>`{3,}|~{3,})[ \t]*$")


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


def compact_lines(lines: list[str]) -> list[str]:
    """Return the lines with tables compacted outside fenced code blocks.

    Lines inside fenced code blocks are literal examples and pass through
    unchanged; a fence opens with at least three backticks or tildes and
    closes with a fence of the same character at least as long.

    Args:
        lines (list[str]): Lines of one file, including line endings.

    Returns:
        list[str]: The lines with compaction applied outside fences.
    """
    compacted = []
    open_marker = ""
    for line in lines:
        body = line.rstrip("\r\n")
        if open_marker:
            compacted.append(line)
            closing = CLOSING_FENCE.match(body)
            if (
                closing
                and closing.group("marker")[0] == open_marker[0]
                and len(closing.group("marker")) >= len(open_marker)
            ):
                open_marker = ""
            continue
        opening = OPENING_FENCE.match(body)
        if opening:
            open_marker = opening.group("marker")
            compacted.append(line)
            continue
        compacted.append(compact(line))
    return compacted


def main() -> int:
    """Compact the tables of every file passed as argument, in place.

    Returns:
        int: Always 0; unreadable files raise an exception instead of an exit code.
    """
    for path in sys.argv[1:]:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines(keepends=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.writelines(compact_lines(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
