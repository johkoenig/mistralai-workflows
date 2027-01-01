# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for the executable work-branch naming contract (EG-DEV-21)."""

import io
import sys
from contextlib import redirect_stdout
import unittest
from unittest.mock import patch

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_branch_name
from check_branch_name import FORBIDDEN_PREFIXES, is_valid_branch_name


class BranchNameTests(unittest.TestCase):
    """Cover arbitrary allowed prefixes, the forbidden list, and invalid forms."""

    def test_any_lowercase_prefix_is_allowed(self) -> None:
        """Any lowercase prefix is allowed, including initials and technical names."""
        valid_names = (
            "djk/42-update-dependencies",
            "ab/fixed-login",
            "feature/update-dependencies",
            "fix/login-timeout",
            "release/v1-2-0",
            "maint/cleanup",
            "random/update-dependencies",
            "dependabot/update-dependencies",
            "vibe/update-dependencies",
        )
        for name in valid_names:
            with self.subTest(name=name):
                self.assertTrue(is_valid_branch_name(name))

    def test_forbidden_prefixes_fail(self) -> None:
        """Feat and bugfix are forbidden to avoid duplicates with feature and fix."""
        self.assertEqual(("feat", "bugfix"), FORBIDDEN_PREFIXES)
        for name in ("feat/42-new-login", "feat/new-login", "bugfix/42-login", "bugfix/login"):
            with self.subTest(name=name):
                self.assertFalse(is_valid_branch_name(name))

    def test_optional_issue_number_form(self) -> None:
        """The issue-number form is accepted with any allowed prefix."""
        self.assertTrue(is_valid_branch_name("djk/42-update-dependencies"))
        self.assertTrue(is_valid_branch_name("release/7-bump-version"))
        self.assertFalse(is_valid_branch_name("feat/42-new-login"))

    def test_dependabot_native_names_are_valid(self) -> None:
        """Dependabot branches keep their native generated names (EG-DEV-21)."""
        valid_names = (
            "dependabot/github_actions/actions/checkout-7.0.1",
            "dependabot/github_actions/actions/setup-python-7.1.0",
            "dependabot/github_actions/actions/setup-node-7.2.0",
            "dependabot/pip/requests-2.32.0",
            "dependabot/npm_and_yarn/package-1.0.0",
        )
        for name in valid_names:
            with self.subTest(name=name):
                self.assertTrue(is_valid_branch_name(name))

    def test_dependabot_native_names_stay_lowercase_and_nonempty(self) -> None:
        """Uppercase or empty native dependabot names fail."""
        for name in ("dependabot/github_actions/Actions/checkout-7.0.1", "dependabot/"):
            with self.subTest(name=name):
                self.assertFalse(is_valid_branch_name(name))

    def test_invalid_branch_names_fail(self) -> None:
        """Uppercase, underscores, extra slashes, and missing descriptions fail."""
        invalid_names = (
            "main",
            "djk/42-Update-dependencies",
            "djk/42-update_dependencies",
            "fix/42-update-dependencies/extra",
            "fix/-update-dependencies",
            "DJK/42-update",
        )
        for name in invalid_names:
            with self.subTest(name=name):
                self.assertFalse(is_valid_branch_name(name))

    def test_main_entry_point(self) -> None:
        """The branch CLI covers usage, invalid input, and successful validation."""
        cases: tuple[tuple[list[str], int], ...] = (([], 2), (["not-a-branch"], 1), (["djk/valid-branch"], 0))
        for arguments, expected in cases:
            with self.subTest(arguments=arguments):
                with patch.object(sys, "argv", ["check_branch_name.py", *arguments]), redirect_stdout(io.StringIO()):
                    self.assertEqual(expected, check_branch_name.main())


if __name__ == "__main__":
    unittest.main()
