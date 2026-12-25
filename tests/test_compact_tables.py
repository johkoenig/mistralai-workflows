# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for the Markdown table compactor (EG-DOC-31)."""

import os
import sys
import tempfile
import unittest

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import compact_tables


class CompactTests(unittest.TestCase):
    """Separator rows and data rows become compact; other lines pass through."""

    def test_padded_separator_is_tightened(self) -> None:
        """A stock mdformat-gfm separator becomes the space-free form."""
        self.assertEqual("|---|---|", compact_tables.compact("| --- | --- |"))

    def test_alignment_colons_survive(self) -> None:
        """Alignment colons remain in place while spaces disappear."""
        self.assertEqual("|:---|---:|", compact_tables.compact("| :--- | ---: |"))

    def test_dash_padded_separator_is_collapsed(self) -> None:
        """mdformat-gfm dash-padding collapses to three dashes per column."""
        self.assertEqual(
            "|---|---|",
            compact_tables.compact("|-------------------|------------------------------------------|"),
        )

    def test_padded_data_row_is_compacted(self) -> None:
        """Aligned data rows shrink to exactly the necessary width."""
        self.assertEqual(
            "| ID | Title |",
            compact_tables.compact("| ID     | Title               |"),
        )

    def test_compact_data_row_is_unchanged(self) -> None:
        """Already compact rows are idempotent."""
        self.assertEqual("| a | b |", compact_tables.compact("| a | b |"))

    def test_non_table_lines_are_unchanged(self) -> None:
        """Prose, content rows without padding, and empty lines pass through."""
        for line in ("prose | with | pipes", "", "|---|---|", "no table at all"):
            with self.subTest(line=line):
                self.assertEqual(line, compact_tables.compact(line))


class MainTests(unittest.TestCase):
    """main() compacts the given files in place."""

    def test_main_compacts_file_in_place(self) -> None:
        """Padded separators and aligned rows are rewritten, the rest stays."""
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "table.md")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("| a    | b |\n| --- | --- |\n| 1 | 2 |\n")
            argv = sys.argv
            sys.argv = ["compact_tables.py", path]
            try:
                self.assertEqual(0, compact_tables.main())
            finally:
                sys.argv = argv
            with open(path, encoding="utf-8") as handle:
                self.assertEqual("| a | b |\n|---|---|\n| 1 | 2 |\n", handle.read())


if __name__ == "__main__":
    unittest.main()
