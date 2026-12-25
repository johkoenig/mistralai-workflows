# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_authors.py (EG-LAW-20). Synthetic data only."""

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_authors as authors


class IsHumanAuthorTests(unittest.TestCase):
    """Bot and AI tool identities are filtered out."""

    def test_human_passes(self) -> None:
        self.assertTrue(authors.is_human_author("Jane Doe", "jane@example.com"))

    def test_bot_filtered(self) -> None:
        self.assertFalse(authors.is_human_author("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com"))

    def test_ai_tool_name_filtered(self) -> None:
        self.assertFalse(authors.is_human_author("Mistral Vibe", "someone@example.com"))

    def test_ai_tool_email_domain_filtered(self) -> None:
        self.assertFalse(authors.is_human_author("Vibe Nuage Agent", "vibe@mistral.ai"))


class MissingAuthorsTests(unittest.TestCase):
    """Human contributors must be named in AUTHORS.md."""

    def test_named_contributor_passes(self) -> None:
        text = "- Jane Doe ([@jane](https://github.com/jane))\n"
        self.assertEqual([], authors.missing_authors([("Jane Doe", "jane@example.com")], text))

    def test_missing_contributor_fails(self) -> None:
        errors = authors.missing_authors([("Jane Doe", "jane@example.com")], "- Someone Else\n")
        self.assertEqual(["Jane Doe"], errors)

    def test_non_human_authors_ignored(self) -> None:
        identities = [
            ("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com"),
            ("Mistral Vibe", "vibe@mistral.ai"),
        ]
        self.assertEqual([], authors.missing_authors(identities, "- Nobody\n"))

    def test_substring_does_not_count(self) -> None:
        """A similar name must not satisfy the check."""
        errors = authors.missing_authors([("Jan Doe", "jan@example.com")], "- Jan Doeman\n")
        self.assertEqual(["Jan Doe"], errors)


class MainTests(unittest.TestCase):
    """The CLI compares git history against AUTHORS.md."""

    def test_git_failure_returns_2(self) -> None:
        with patch.object(authors, "git_authors", side_effect=RuntimeError("boom")):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(2, authors.main())


class RepositoryTests(unittest.TestCase):
    """The real repository names every human contributor (EG-LAW-20)."""

    def test_repository_authors_are_named(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            code = authors.main()
        self.assertEqual(code, 0, output.getvalue())


if __name__ == "__main__":
    unittest.main()
