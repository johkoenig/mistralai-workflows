# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for the AI attribution check (EG-DEV-40)."""

import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_ai_attribution

HUMAN = ("Jane Developer", "jane@example.com")
AI = ("Mistral Vibe", "vibe@mistral.ai")


def run_check(commits: list[tuple[str, str, str]], env: dict[str, str] | None = None) -> tuple[int, str]:
    """Run main() against fabricated commits and return (exit code, output).

    Args:
        commits (list[tuple[str, str, str]]): Fabricated (author name, author email,
            message) tuples that replace the real git log output.
        env (dict[str, str] | None): Environment variables for the run, or None
            for an empty environment.

    Returns:
        tuple[int, str]: (exit code, printed output) of the check.
    """
    with patch.object(check_ai_attribution, "get_commits", return_value=commits), \
         patch.object(sys, "argv", ["check_ai_attribution.py", "base", "head"]), \
         patch.dict(os.environ, env or {}, clear=True), \
         redirect_stdout(io.StringIO()) as out:
        code = check_ai_attribution.main()
    return code, out.getvalue()


class AiAttributionTests(unittest.TestCase):
    """Cover the DEV-40 disclosure form and its failure modes."""

    def test_plain_human_commit_passes(self) -> None:
        code, _ = run_check([(*HUMAN, "fix(core): repair parsing")])
        self.assertEqual(0, code)

    def test_ai_coauthor_without_model_line_passes(self) -> None:
        """Known AI tool as Co-Authored-By is sufficient — no model line needed."""
        msg = "feat(api): add endpoint\n\nCo-Authored-By: Mistral Vibe <vibe@mistral.ai>"
        code, _ = run_check([(*HUMAN, msg)])
        self.assertEqual(0, code)

    def test_assisted_by_line_passes(self) -> None:
        """Assisted-by line is allowed (no longer retired)."""
        msg = "fix(core): repair parsing\n\nAssisted-by: mistral-large-4-0"
        code, _ = run_check([(*HUMAN, msg)])
        self.assertEqual(0, code)

    def test_model_line_without_ai_coauthor_passes(self) -> None:
        """Model line alone is sufficient attribution."""
        msg = "fix(core): repair parsing\n\nAI: mistral-large-4-0"
        code, _ = run_check([(*HUMAN, msg)])
        self.assertEqual(0, code)

    def test_ai_author_without_human_operator_fails(self) -> None:
        """AI as author without human co-author is a blocking error."""
        msg = "feat(api): add endpoint\n\nAI: mistral-large-4-0"
        code, out = run_check([(*AI, msg)])
        self.assertEqual(1, code)
        self.assertIn("operator", out)

    def test_ai_author_with_human_coauthor_warns(self) -> None:
        """AI as author WITH human co-author is a warning (soft fail, exit 0)."""
        msg = ("feat(api): add endpoint\n\n"
               "Co-Authored-By: Jane Developer <jane@example.com>\n"
               "AI: mistral-large-4-0")
        code, out = run_check([(*AI, msg)])
        self.assertEqual(0, code)
        self.assertIn("WARNING", out)

    def test_baseline_redirects_range(self) -> None:
        """With BASELINE_SHA the check runs baseline..head instead of base..head."""
        msg = ("feat(api): add endpoint\n\n"
               "Co-Authored-By: Mistral Vibe <vibe@mistral.ai>\n"
               "AI: mistral-large-4-0")
        with patch.object(check_ai_attribution, "is_ancestor", return_value=True), \
             patch.object(check_ai_attribution, "get_commits", return_value=[(*HUMAN, msg)]) as get, \
             patch.object(sys, "argv", ["check_ai_attribution.py", "base", "head"]), \
             patch.dict(os.environ, {"BASELINE_SHA": "baseline-sha"}, clear=True), \
             redirect_stdout(io.StringIO()):
            code = check_ai_attribution.main()
        self.assertEqual(0, code)
        get.assert_called_once_with("baseline-sha", "head")

    def test_baseline_not_ancestor_fails(self) -> None:
        """A baseline outside the head history is a configuration error."""
        with patch.object(check_ai_attribution, "is_ancestor", return_value=False):
            code, out = run_check([], env={"BASELINE_SHA": "baseline-sha"})
        self.assertEqual(2, code)
        self.assertIn("not an ancestor", out)

    def test_baseline_swallowing_range_fails_honestly(self) -> None:
        """An empty effective range although base..head is non-empty is an error."""
        with patch.object(check_ai_attribution, "is_ancestor", return_value=True):
            code, out = run_check([], env={"BASELINE_SHA": "baseline-sha"})
        self.assertEqual(2, code)
        self.assertIn("empty commit range", out)


if __name__ == "__main__":
    unittest.main()
