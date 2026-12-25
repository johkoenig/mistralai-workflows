# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_pr_issue_ref.py (EG-DEV-30)."""

import io
import json
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
from check_pr_issue_ref import main, validate_pull_request


def make_pr(body: str | None, login: str = "johkoenig") -> dict[str, object]:
    """Build a synthetic pull request payload.

    Args:
        body (str | None): Pull request body text, or None for a missing body.
        login (str): GitHub login of the pull request author.

    Returns:
        dict[str, object]: Synthetic payload with `body` and `user` keys.
    """
    return {"body": body, "user": {"login": login}}


class ValidatePullRequestTests(unittest.TestCase):
    """Issue reference required, dependabot exempt."""

    def test_closes_keyword_passes(self) -> None:
        self.assertEqual([], validate_pull_request(make_pr("Closes #42")))

    def test_multiple_references_pass(self) -> None:
        self.assertEqual([], validate_pull_request(make_pr("Refs #1 and fixes #2")))

    def test_issue_url_passes(self) -> None:
        self.assertEqual([], validate_pull_request(make_pr("See https://github.com/o/r/issues/42")))

    def test_missing_reference_fails(self) -> None:
        errors = validate_pull_request(make_pr("No issue here"))
        self.assertTrue(any("must reference an issue" in error for error in errors))

    def test_empty_body_fails(self) -> None:
        self.assertTrue(validate_pull_request(make_pr(None)))
        self.assertTrue(validate_pull_request(make_pr("")))

    def test_dependabot_actor_is_exempt(self) -> None:
        self.assertEqual([], validate_pull_request(make_pr("Bumps x from 1 to 2", login="dependabot[bot]")))

    def test_other_bots_are_not_exempt(self) -> None:
        errors = validate_pull_request(make_pr("no ref", login="somebot[bot]"))
        self.assertTrue(errors)


class MainTests(unittest.TestCase):
    """The CLI reads and validates the event payload."""

    def run_event(self, payload: object) -> tuple[int, str]:
        """Run main() against a synthetic event payload written to a temporary file.

        Args:
            payload (object): Event payload to serialize as JSON into GITHUB_EVENT_PATH.

        Returns:
            tuple[int, str]: Exit code of main() and its captured stdout.
        """
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event_path.write_text(json.dumps(payload), encoding="utf-8")
            output = io.StringIO()
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}), redirect_stdout(output):
                code = main()
            return code, output.getvalue()

    def test_valid_pull_request_passes(self) -> None:
        code, _ = self.run_event({"pull_request": make_pr("Closes #42")})
        self.assertEqual(code, 0)

    def test_invalid_pull_request_fails(self) -> None:
        code, out = self.run_event({"pull_request": make_pr("no reference")})
        self.assertEqual(code, 1)
        self.assertIn("must reference an issue", out)

    def test_dependabot_event_passes(self) -> None:
        code, _ = self.run_event({"pull_request": make_pr("Bumps y", login="dependabot[bot]")})
        self.assertEqual(code, 0)

    def test_missing_event_path(self) -> None:
        with patch.dict(os.environ, {}, clear=True), redirect_stdout(io.StringIO()):
            self.assertEqual(2, main())

    def test_malformed_event(self) -> None:
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event_path.write_text("{", encoding="utf-8")
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}), redirect_stdout(io.StringIO()):
                self.assertEqual(2, main())

    def test_event_without_pull_request(self) -> None:
        code, _ = self.run_event({"issue": {"number": 1}})
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
