# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_doc_links.py (EG-DOC-32)."""

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_doc_links as links


class SlugTests(unittest.TestCase):
    """GitHub anchor slug rules."""

    def test_simple_heading(self) -> None:
        self.assertEqual(links.slugify("By last change"), "by-last-change")

    def test_punctuation_removed(self) -> None:
        self.assertEqual(links.slugify("EG-DEV-50: all checks are green"), "eg-dev-50-all-checks-are-green")

    def test_umlauts_kept(self) -> None:
        self.assertEqual(links.slugify("Änderungen übersicht"), "änderungen-übersicht")


class CheckFileTests(unittest.TestCase):
    """Internal links, anchors, and external URL forms."""

    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_valid_internal_link_passes(self) -> None:
        self.write("b.md", "# Target\n")
        path = self.write("a.md", "[x](b.md)\n")
        self.assertEqual([], links.check_file(path, self.root))

    def test_directory_link_passes(self) -> None:
        (self.root / "docs").mkdir()
        path = self.write("a.md", "[x](docs/)\n")
        self.assertEqual([], links.check_file(path, self.root))

    def test_missing_target_fails(self) -> None:
        path = self.write("a.md", "[x](nope.md)\n")
        errors = links.check_file(path, self.root)
        self.assertTrue(any("missing link target" in error for error in errors))

    def test_valid_anchor_passes(self) -> None:
        self.write("b.md", "# By last change\n")
        path = self.write("a.md", "[x](b.md#by-last-change)\n")
        self.assertEqual([], links.check_file(path, self.root))

    def test_same_file_anchor_passes(self) -> None:
        path = self.write("a.md", "# Section One\n\n[x](#section-one)\n")
        self.assertEqual([], links.check_file(path, self.root))

    def test_missing_anchor_fails(self) -> None:
        self.write("b.md", "# Other\n")
        path = self.write("a.md", "[x](b.md#nope)\n")
        errors = links.check_file(path, self.root)
        self.assertTrue(any("missing anchor" in error for error in errors))

    def test_external_https_skipped(self) -> None:
        path = self.write("a.md", "[x](https://example.com/page)\n")
        self.assertEqual([], links.check_file(path, self.root))

    def test_external_http_fails(self) -> None:
        path = self.write("a.md", "[x](http://example.com/page)\n")
        errors = links.check_file(path, self.root)
        self.assertTrue(any("must use HTTPS" in error for error in errors))

    def test_mailto_passes(self) -> None:
        path = self.write("a.md", "[x](mailto:dev@example.com)\n")
        self.assertEqual([], links.check_file(path, self.root))

    def test_link_leaving_repository_fails(self) -> None:
        path = self.write("a.md", "[x](../outside.md)\n")
        errors = links.check_file(path, self.root)
        self.assertTrue(any("leaves the repository" in error for error in errors))

    def test_reference_definition_checked(self) -> None:
        path = self.write("a.md", "[ref]: missing.md\n")
        errors = links.check_file(path, self.root)
        self.assertTrue(any("missing link target" in error for error in errors))

    def test_reference_definition_external_passes(self) -> None:
        path = self.write("a.md", "[ref]: https://example.com\n")
        self.assertEqual([], links.check_file(path, self.root))


class MainTests(unittest.TestCase):
    """The CLI scans git-tracked Markdown files."""

    def test_git_failure_returns_2(self) -> None:
        with patch("subprocess.run") as run:
            run.return_value.returncode = 1
            run.return_value.stderr = "boom"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(2, links.main())

    def test_no_files_skips(self) -> None:
        with patch("subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = ""
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(0, links.main())
            self.assertIn("SKIP", output.getvalue())


class RepositoryTests(unittest.TestCase):
    """The real repository passes its own link check (EG-DOC-32)."""

    def test_repository_links_are_valid(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            code = links.main()
        self.assertEqual(code, 0, output.getvalue())


if __name__ == "__main__":
    unittest.main()
