# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_spdx_headers.py (EG-LAW-11, both spacings accepted)."""

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_spdx_headers as spdx

LICENSE = "SPDX-License-Identifier: MIT"
COPYRIGHT = "SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors"


class HeaderErrorTests(unittest.TestCase):
    """header_errors accepts both spacings and rejects everything else."""

    def test_contiguous_comment_lines_pass(self) -> None:
        text = f"# {LICENSE}\n# {COPYRIGHT}\n\ncode\n"
        self.assertEqual(spdx.header_errors(text), [])

    def test_blank_line_between_passes(self) -> None:
        text = f"<!-- {LICENSE} -->\n\n<!-- {COPYRIGHT} -->\n\n# Title\n"
        self.assertEqual(spdx.header_errors(text), [])

    def test_block_comment_form_passes(self) -> None:
        text = f"<!--\n{LICENSE}\n{COPYRIGHT}\n-->\n\n# Title\n"
        self.assertEqual(spdx.header_errors(text), [])

    def test_headers_after_frontmatter_pass(self) -> None:
        text = f"---\nid: EG-COD-10\n---\n\n<!-- {LICENSE} -->\n\n<!-- {COPYRIGHT} -->\n"
        self.assertEqual(spdx.header_errors(text), [])

    def test_missing_license_fails(self) -> None:
        errors = spdx.header_errors(f"# {COPYRIGHT}\n")
        self.assertTrue(any("SPDX-License-Identifier" in error for error in errors))

    def test_missing_copyright_fails(self) -> None:
        errors = spdx.header_errors(f"# {LICENSE}\n")
        self.assertTrue(any("SPDX-FileCopyrightText" in error for error in errors))

    def test_two_blank_lines_fail(self) -> None:
        text = f"# {LICENSE}\n\n\n# {COPYRIGHT}\n"
        errors = spdx.header_errors(text)
        self.assertTrue(any("contiguous or separated by one blank line" in error for error in errors))

    def test_non_blank_separator_fails(self) -> None:
        text = f"# {LICENSE}\n# some other comment\n# {COPYRIGHT}\n"
        errors = spdx.header_errors(text)
        self.assertTrue(any("only a blank line" in error for error in errors))

    def test_wrong_order_fails(self) -> None:
        text = f"# {COPYRIGHT}\n# {LICENSE}\n"
        errors = spdx.header_errors(text)
        self.assertTrue(any("before the license header" in error for error in errors))

    def test_no_headers_at_all_fails(self) -> None:
        errors = spdx.header_errors("# just a comment\n")
        self.assertEqual(len(errors), 2)


class MainTests(unittest.TestCase):
    """main wires the file scan and the per-file validation together."""

    def run_main(self, files: list[str], errors_by_file: dict[str, list[str]]) -> tuple[int, str]:
        """Run main() with a mocked file list and per-content header errors.

        Args:
            files (list[str]): File paths that the mocked commentable_files returns.
            errors_by_file (dict[str, list[str]]): Header errors keyed by file content (read_text returns "content").

        Returns:
            tuple[int, str]: Exit code of main() and its captured stdout.
        """
        buffer = io.StringIO()
        with (
            mock.patch.object(spdx, "commentable_files", return_value=files),
            mock.patch.object(spdx, "header_errors", side_effect=lambda text: errors_by_file.get(text, [])),
            mock.patch.object(Path, "read_text", side_effect=lambda *a, **k: "content"),
            redirect_stdout(buffer),
        ):
            code = spdx.main()
        return code, buffer.getvalue()

    def test_git_failure_returns_2(self) -> None:
        with (
            mock.patch.object(spdx, "commentable_files", side_effect=RuntimeError("boom")),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(spdx.main(), 2)

    def test_no_files_skips(self) -> None:
        code, out = self.run_main([], {})
        self.assertEqual(code, 0)
        self.assertIn("SKIP", out)

    def test_all_valid_passes(self) -> None:
        code, out = self.run_main(["a.md", "b.py"], {})
        self.assertEqual(code, 0)
        self.assertIn("2 files", out)

    def test_violation_fails(self) -> None:
        code, out = self.run_main(["a.md"], {"content": ["missing SPDX-License-Identifier: header"]})
        self.assertEqual(code, 1)
        self.assertIn("a.md", out)


class RepositoryTests(unittest.TestCase):
    """The real repository passes its own SPDX check (EG-LAW-11)."""

    def test_repository_headers_are_valid(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = spdx.main()
        self.assertEqual(code, 0, buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
