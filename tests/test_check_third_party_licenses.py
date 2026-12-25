# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_third_party_licenses.py (EG-LAW-21)."""

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_third_party_licenses as tpl


class DeclaredDependenciesTests(unittest.TestCase):
    """Requirements parsing extracts package names."""

    def test_pinned_names_extracted(self) -> None:
        text = "# comment\n\nmdformat==1.0.0\ncoverage==7.18.0\n"
        self.assertEqual(["mdformat", "coverage"], tpl.declared_dependencies(text))

    def test_extras_and_markers_stripped(self) -> None:
        text = "package[extra]==1.0 ; python_version > '3'\n"
        self.assertEqual(["package"], tpl.declared_dependencies(text))

    def test_empty_and_comments_ignored(self) -> None:
        self.assertEqual([], tpl.declared_dependencies("# only a comment\n\n"))


class LicenseErrorsTests(unittest.TestCase):
    """Dependency names must appear in the licenses document."""

    def test_listed_dependency_passes(self) -> None:
        text = "| [mdformat](https://pypi.org/project/mdformat/) | formatter | MIT |\n"
        self.assertEqual([], tpl.license_errors(["mdformat"], text))

    def test_missing_dependency_fails(self) -> None:
        errors = tpl.license_errors(["coverage"], "| mdformat | MIT |\n")
        self.assertTrue(any("coverage" in error for error in errors))

    def test_substring_does_not_count(self) -> None:
        """mdformat-gfm listed does not satisfy a mdformat requirement."""
        text = "| [mdformat-gfm](https://pypi.org/project/mdformat-gfm/) | plugin | MIT |\n"
        errors = tpl.license_errors(["mdformat"], text)
        self.assertTrue(any("mdformat" in error for error in errors))

    def test_case_insensitive(self) -> None:
        text = "| [Markdown-it-py](https://example.com) | parser | MIT |\n"
        self.assertEqual([], tpl.license_errors(["markdown-it-py"], text))


class MainTests(unittest.TestCase):
    """The CLI scans requirements files against the licenses document."""

    def test_git_failure_returns_2(self) -> None:
        with patch("subprocess.run") as run:
            run.return_value.returncode = 1
            run.return_value.stderr = "boom"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(2, tpl.main())

    def test_no_requirements_files_skips(self) -> None:
        with patch("subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = ""
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(0, tpl.main())
            self.assertIn("SKIP", output.getvalue())


class RepositoryTests(unittest.TestCase):
    """The real repository lists all its declared dependencies (EG-LAW-21)."""

    def test_repository_dependencies_are_listed(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            code = tpl.main()
        self.assertEqual(code, 0, output.getvalue())


if __name__ == "__main__":
    unittest.main()
