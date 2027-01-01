# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_pinned_installs.py (EG-COD-21)."""

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_pinned_installs as pins


class WorkflowTextTests(unittest.TestCase):
    """Workflow install commands must be hard-pinned."""

    def test_pinned_pip_install_passes(self) -> None:
        text = "        run: pip install mdformat==1.0.0 coverage==7.18.0\n"
        self.assertEqual([], pins.check_workflow_text(text, "eg.yml"))

    def test_unpinned_pip_install_fails(self) -> None:
        text = "        run: pip install mdformat mdformat-gfm\n"
        errors = pins.check_workflow_text(text, "eg.yml")
        self.assertEqual(2, len(errors))
        self.assertTrue(all("unpinned pip install" in error for error in errors))

    def test_requirements_file_install_passes(self) -> None:
        text = "        run: pip install -r requirements-ci.txt\n"
        self.assertEqual([], pins.check_workflow_text(text, "eg.yml"))

    def test_pip3_and_module_forms_caught(self) -> None:
        text = "        run: pip3 install coverage\n        run: python3 -m pip install mdformat\n"
        errors = pins.check_workflow_text(text, "eg.yml")
        self.assertEqual(2, len(errors))

    def test_pinned_npx_passes(self) -> None:
        text = '        run: npx --yes markdownlint-cli2@0.25.0 --config .markdownlint.yaml "**/*.md"\n'
        self.assertEqual([], pins.check_workflow_text(text, "eg.yml"))

    def test_scoped_pinned_npx_passes(self) -> None:
        text = "        run: npx --yes @commitlint/cli@19.8.1 --from abc --to HEAD\n"
        self.assertEqual([], pins.check_workflow_text(text, "eg.yml"))

    def test_unpinned_npx_fails(self) -> None:
        text = '        run: npx --yes markdownlint-cli2 --config .markdownlint.yaml "**/*.md"\n'
        errors = pins.check_workflow_text(text, "eg.yml")
        self.assertTrue(any("unpinned npx install" in error for error in errors))

    def test_non_install_lines_ignored(self) -> None:
        text = "        run: python3 .github/workflows/tools/check_changelog.py\n      - uses: actions/checkout@abc123 # v7\n"
        self.assertEqual([], pins.check_workflow_text(text, "eg.yml"))


class RequirementsTextTests(unittest.TestCase):
    """Requirements files must pin every dependency with ==."""

    def test_pinned_requirements_pass(self) -> None:
        text = "# comment\n\nmdformat==1.0.0\ncoverage==7.18.0\n"
        self.assertEqual([], pins.check_requirements_text(text, "requirements-ci.txt"))

    def test_unpinned_requirement_fails(self) -> None:
        text = "mdformat==1.0.0\ncoverage\n"
        errors = pins.check_requirements_text(text, "requirements-ci.txt")
        self.assertTrue(any("not hard-pinned" in error for error in errors))

    def test_range_requirement_fails(self) -> None:
        text = "mdformat>=0.7\n"
        errors = pins.check_requirements_text(text, "requirements-ci.txt")
        self.assertTrue(errors)


class MainTests(unittest.TestCase):
    """The CLI scans git-tracked workflows and requirements files."""

    def test_git_failure_returns_2(self) -> None:
        with patch("subprocess.run") as run:
            run.return_value.returncode = 1
            run.return_value.stderr = "boom"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(2, pins.main())

    def test_clean_tree_passes(self) -> None:
        with patch("subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = ""
            with redirect_stdout(io.StringIO()):
                self.assertEqual(0, pins.main())


class RepositoryTests(unittest.TestCase):
    """The real repository passes its own pinning check (EG-COD-21)."""

    def test_repository_installs_are_pinned(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            code = pins.main()
        self.assertEqual(code, 0, output.getvalue())


if __name__ == "__main__":
    unittest.main()
