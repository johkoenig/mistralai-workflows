# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_spdx_headers.py (EG-LAW-11 format matrix)."""

import io
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_spdx_headers as spdx

LICENSE = "SPDX-License-Identifier: MIT"
COPYRIGHT = "SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors"


class ClassifyFileTests(unittest.TestCase):
    """classify_file maps every matrix row and exempts non-comment formats."""

    def test_suffix_formats_are_classified(self) -> None:
        cases = {
            "tool.py": spdx._PY_LINES,
            "script.sh": spdx._HASH_SHEBANG,
            "script.bash": spdx._HASH_SHEBANG,
            "config.yaml": spdx._HASH_LINES,
            "config.yml": spdx._HASH_LINES,
            "config.toml": spdx._HASH_LINES,
            "module.mjs": spdx._JS_LINES,
            "module.js": spdx._JS_LINES,
            "module.cjs": spdx._JS_LINES,
            "module.ts": spdx._JS_LINES,
            "component.tsx": spdx._JS_LINES,
            "doc.md": spdx._MD_BLOCK,
            "doc.mdx": spdx._MDX_BLOCK,
            "image.dockerfile": spdx._HASH_LINES,
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertIs(spdx.classify_file(path), expected)

    def test_filename_formats_are_classified(self) -> None:
        cases = {
            "Dockerfile": spdx._HASH_LINES,
            "CODEOWNERS": spdx._HASH_LINES,
            ".gitignore": spdx._HASH_LINES,
            ".dockerignore": spdx._HASH_LINES,
            ".trivyignore": spdx._HASH_LINES,
            ".editorconfig": spdx._EDITORCONFIG_LINES,
            "sub/Dockerfile": spdx._HASH_LINES,
            "sub/CODEOWNERS": spdx._HASH_LINES,
            "sub/.gitignore": spdx._HASH_LINES,
            "sub/.editorconfig": spdx._EDITORCONFIG_LINES,
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertIs(spdx.classify_file(path), expected)

    def test_exempt_formats_return_none(self) -> None:
        for path in ("notes.txt", "data.json", "LICENSE", "sub/LICENSE", "sub/notes.txt", "sub/data.json"):
            with self.subTest(path=path):
                self.assertIsNone(spdx.classify_file(path))

    def test_unknown_formats_return_none(self) -> None:
        for path in ("image.png", "archive.zip", "Makefile", "unknown.xyz"):
            with self.subTest(path=path):
                self.assertIsNone(spdx.classify_file(path))


class CommentableFilesTests(unittest.TestCase):
    """commentable_files applies the format matrix and the documented .agents/ exclusion."""

    def run_commentable_files(self, ls_files_output: str) -> list[str]:
        """Return the paths commentable_files reports for a mocked `git ls-files` output.

        Args:
            ls_files_output (str): Simulated stdout of `git ls-files`.

        Returns:
            list[str]: The paths commentable_files returns.
        """
        completed = mock.Mock(returncode=0, stdout=ls_files_output, stderr="")
        with mock.patch.object(subprocess, "run", return_value=completed):
            return spdx.commentable_files(Path("."))

    def test_agents_tree_is_excluded(self) -> None:
        # Repo adaptation (owner decision 2026-12-25, issues #276/#308): the vendored
        # .agents/ tree is third-party content without SPDX headers.
        files = self.run_commentable_files(".agents/skills/capability-workflows/SKILL.md\nREADME.md\n")
        self.assertEqual(["README.md"], files)

    def test_exempt_formats_are_excluded(self) -> None:
        files = self.run_commentable_files("data.json\nnotes.txt\nLICENSE\nmodule.py\n")
        self.assertEqual(["module.py"], files)


class HeaderErrorTests(unittest.TestCase):
    """header_errors validates comment style, position, order and spacing per format."""

    def assert_clean(self, text: str, spec: spdx.FormatSpec) -> None:
        """Assert that header_errors reports no violations.

        Args:
            text (str): File content to validate.
            spec (spdx.FormatSpec): Format spec to validate against.
        """
        self.assertEqual(spdx.header_errors(text, spec), [])

    def assert_error(self, text: str, spec: spdx.FormatSpec, fragment: str) -> None:
        """Assert that header_errors reports a violation containing fragment.

        Args:
            text (str): File content to validate.
            spec (spdx.FormatSpec): Format spec to validate against.
            fragment (str): Substring expected in at least one error message.
        """
        errors = spdx.header_errors(text, spec)
        self.assertTrue(any(fragment in error for error in errors), f"expected {fragment!r} in {errors}")

    def test_hash_line_contiguous_passes(self) -> None:
        self.assert_clean(f"# {LICENSE}\n# {COPYRIGHT}\n\ncode\n", spdx._HASH_LINES)

    def test_hash_line_blank_line_passes(self) -> None:
        self.assert_clean(f"# {LICENSE}\n\n# {COPYRIGHT}\n\ncode\n", spdx._HASH_LINES)

    def test_hash_line_missing_license_fails(self) -> None:
        self.assert_error(f"# {COPYRIGHT}\n", spdx._HASH_LINES, "SPDX-License-Identifier")

    def test_hash_line_missing_copyright_fails(self) -> None:
        self.assert_error(f"# {LICENSE}\n", spdx._HASH_LINES, "SPDX-FileCopyrightText")

    def test_hash_line_wrong_order_fails(self) -> None:
        self.assert_error(f"# {COPYRIGHT}\n# {LICENSE}\n", spdx._HASH_LINES, "before the license header")

    def test_hash_line_two_blank_lines_fail(self) -> None:
        self.assert_error(f"# {LICENSE}\n\n\n# {COPYRIGHT}\n", spdx._HASH_LINES, "contiguous or separated by one blank line")

    def test_hash_line_non_blank_separator_fails(self) -> None:
        self.assert_error(f"# {LICENSE}\n# other\n# {COPYRIGHT}\n", spdx._HASH_LINES, "only a blank line")

    def test_hash_line_after_code_fails(self) -> None:
        self.assert_error(f"code\n# {LICENSE}\n# {COPYRIGHT}\n", spdx._HASH_LINES, "leading comment block")

    def test_hash_line_wrong_comment_style_fails(self) -> None:
        self.assert_error(f"// {LICENSE}\n// {COPYRIGHT}\n", spdx._HASH_LINES, "leading comment block")

    def test_hash_line_tag_outside_comment_fails(self) -> None:
        self.assert_error(f"{LICENSE}\n# {COPYRIGHT}\n", spdx._HASH_LINES, "SPDX-License-Identifier")

    def test_python_shebang_passes(self) -> None:
        self.assert_clean(f"#!/usr/bin/env python3\n# {LICENSE}\n# {COPYRIGHT}\n\ncode\n", spdx._PY_LINES)

    def test_python_encoding_cookie_passes(self) -> None:
        self.assert_clean(f"#!/usr/bin/env python3\n# -*- coding: utf-8 -*-\n# {LICENSE}\n# {COPYRIGHT}\n", spdx._PY_LINES)

    def test_python_shebang_without_header_fails(self) -> None:
        self.assert_error(f"#!/usr/bin/env python3\ncode\n", spdx._PY_LINES, "SPDX-License-Identifier")

    def test_shell_shebang_passes(self) -> None:
        self.assert_clean(f"#!/bin/sh\n# {LICENSE}\n# {COPYRIGHT}\n\necho hi\n", spdx._HASH_SHEBANG)

    def test_js_line_comments_pass(self) -> None:
        self.assert_clean(f"// {LICENSE}\n// {COPYRIGHT}\n\ncode\n", spdx._JS_LINES)

    def test_js_block_comments_pass(self) -> None:
        self.assert_clean(f"/* {LICENSE} */\n/* {COPYRIGHT} */\n\ncode\n", spdx._JS_LINES)

    def test_js_multiline_block_comment_passes(self) -> None:
        self.assert_clean(f"/*\n{LICENSE}\n{COPYRIGHT}\n*/\n\ncode\n", spdx._JS_LINES)

    def test_js_shebang_passes(self) -> None:
        self.assert_clean(f"#!/usr/bin/env node\n// {LICENSE}\n// {COPYRIGHT}\n", spdx._JS_LINES)

    def test_js_hash_comment_fails(self) -> None:
        self.assert_error(f"# {LICENSE}\n# {COPYRIGHT}\n", spdx._JS_LINES, "leading comment block")

    def test_js_after_code_fails(self) -> None:
        self.assert_error(f"const x = 1;\n// {LICENSE}\n// {COPYRIGHT}\n", spdx._JS_LINES, "leading comment block")

    def test_markdown_html_comments_pass(self) -> None:
        self.assert_clean(f"<!-- {LICENSE} -->\n<!-- {COPYRIGHT} -->\n\n# Title\n", spdx._MD_BLOCK)

    def test_markdown_blank_line_between_passes(self) -> None:
        self.assert_clean(f"<!-- {LICENSE} -->\n\n<!-- {COPYRIGHT} -->\n\n# Title\n", spdx._MD_BLOCK)

    def test_markdown_multiline_block_passes(self) -> None:
        self.assert_clean(f"<!--\n{LICENSE}\n{COPYRIGHT}\n-->\n\n# Title\n", spdx._MD_BLOCK)

    def test_markdown_frontmatter_passes(self) -> None:
        self.assert_clean(f"---\nid: EG-COD-10\n---\n\n<!-- {LICENSE} -->\n\n<!-- {COPYRIGHT} -->\n", spdx._MD_BLOCK)

    def test_markdown_hash_comment_fails(self) -> None:
        self.assert_error(f"# {LICENSE}\n# {COPYRIGHT}\n", spdx._MD_BLOCK, "leading comment block")

    def test_markdown_after_content_fails(self) -> None:
        self.assert_error(f"# Title\n\n<!-- {LICENSE} -->\n<!-- {COPYRIGHT} -->\n", spdx._MD_BLOCK, "leading comment block")

    def test_mdx_html_comments_pass(self) -> None:
        self.assert_clean(f"<!-- {LICENSE} -->\n<!-- {COPYRIGHT} -->\n\n# Title\n", spdx._MDX_BLOCK)

    def test_mdx_expression_comments_pass(self) -> None:
        self.assert_clean(f"{{/* {LICENSE} */}}\n{{/* {COPYRIGHT} */}}\n\n# Title\n", spdx._MDX_BLOCK)

    def test_mdx_mixed_comments_pass(self) -> None:
        self.assert_clean(f"<!-- {LICENSE} -->\n{{/* {COPYRIGHT} */}}\n\n# Title\n", spdx._MDX_BLOCK)

    def test_mdx_frontmatter_passes(self) -> None:
        self.assert_clean(f"---\nid: x\n---\n\n{{/* {LICENSE} */}}\n{{/* {COPYRIGHT} */}}\n", spdx._MDX_BLOCK)

    def test_editorconfig_hash_passes(self) -> None:
        self.assert_clean(f"# {LICENSE}\n# {COPYRIGHT}\n\nroot = true\n", spdx._EDITORCONFIG_LINES)

    def test_editorconfig_semicolon_passes(self) -> None:
        self.assert_clean(f"; {LICENSE}\n; {COPYRIGHT}\n\nroot = true\n", spdx._EDITORCONFIG_LINES)

    def test_editorconfig_mixed_markers_pass(self) -> None:
        self.assert_clean(f"# {LICENSE}\n; {COPYRIGHT}\n\nroot = true\n", spdx._EDITORCONFIG_LINES)

    def test_editorconfig_wrong_style_fails(self) -> None:
        self.assert_error(f"// {LICENSE}\n// {COPYRIGHT}\n", spdx._EDITORCONFIG_LINES, "leading comment block")

    def test_no_headers_at_all_fails(self) -> None:
        errors = spdx.header_errors("# just a comment\n", spdx._HASH_LINES)
        self.assertEqual(len(errors), 2)


class MainTests(unittest.TestCase):
    """main wires the file scan and the per-file validation together."""

    def run_main(self, files: list[str], errors_by_file: dict[str, list[str]]) -> tuple[int, str]:
        """Run main() with a mocked file list and per-content header errors.

        Args:
            files (list[str]): File paths that the mocked commentable_files returns.
            errors_by_file (dict[str, list[str]]): Header errors keyed by file content.

        Returns:
            tuple[int, str]: Exit code of main() and its captured stdout.
        """
        buffer = io.StringIO()
        with (
            mock.patch.object(spdx, "commentable_files", return_value=files),
            mock.patch.object(spdx, "classify_file", side_effect=lambda p: spdx._HASH_LINES),
            mock.patch.object(spdx, "header_errors", side_effect=lambda text, spec: errors_by_file.get(text, [])),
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
