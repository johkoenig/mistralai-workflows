# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_pr_issue_ref.py (EG-DEV-30, #163)."""

import io
import json
import os
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import item_event
from check_pr_issue_ref import main, validate_pull_request

TOOLS_DIR = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "tools"


def make_pr(body: str | None, login: str = "johkoenig", labels: tuple[str, ...] = ()) -> dict[str, object]:
    """Build a synthetic pull request payload.

    Args:
        body (str | None): Pull request body text, or None for a missing body.
        login (str): GitHub login of the pull request author.
        labels (tuple[str, ...]): Label names attached to the pull request.

    Returns:
        dict[str, object]: Synthetic payload with `body`, `user`, and `labels` keys.
    """
    return {
        "body": body,
        "user": {"login": login},
        "labels": [{"name": label} for label in labels],
    }


class ValidatePullRequestTests(unittest.TestCase):
    """Issue reference by default; exemptions come only from explicit metadata."""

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

    def test_body_keywords_do_not_exempt(self) -> None:
        """Bodies containing documentation, trivial, or docs fail without an issue reference (AC-1)."""
        for body in (
            "Trivial fix — typo correction. No issue needed.",
            "Documentation update only.",
            "Docs change, nothing else.",
            "This is a doc.",
        ):
            with self.subTest(body=body):
                errors = validate_pull_request(make_pr(body))
                self.assertTrue(any("must reference an issue" in error for error in errors))

    def test_template_body_without_reference_fails(self) -> None:
        """A pull request created from the unchanged current template fails (AC-1)."""
        template = (Path(__file__).resolve().parents[1] / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8")
        errors = validate_pull_request(make_pr(template))
        self.assertTrue(any("must reference an issue" in error for error in errors))

    def test_valid_reference_passes_independently_of_body_keywords(self) -> None:
        """An issue reference passes even when the body also mentions docs keywords (AC-4)."""
        self.assertEqual([], validate_pull_request(make_pr("Documentation for the docs. Closes #42")))

    def test_dependabot_actor_is_exempt(self) -> None:
        self.assertEqual([], validate_pull_request(make_pr("Bumps x from 1 to 2", login="dependabot[bot]")))

    def test_other_bots_are_not_exempt(self) -> None:
        errors = validate_pull_request(make_pr("no ref", login="somebot[bot]"))
        self.assertTrue(errors)

    def test_exempt_labels_pass_without_reference(self) -> None:
        """small-fix, release, and documentation exempt, including mixed-case names (AC-3)."""
        for label in ("small-fix", "release", "documentation", "Small-Fix", "RELEASE", "Documentation"):
            with self.subTest(label=label):
                self.assertEqual([], validate_pull_request(make_pr("no reference", labels=(label,))))

    def test_former_exempt_labels_no_longer_exempt(self) -> None:
        """The labels trivial and docs no longer exempt a pull request (AC-4)."""
        for label in ("trivial", "docs", "Trivial", "DOCS"):
            with self.subTest(label=label):
                errors = validate_pull_request(make_pr("no reference", labels=(label,)))
                self.assertTrue(any("must reference an issue" in error for error in errors))

    def test_unrelated_labels_do_not_exempt(self) -> None:
        errors = validate_pull_request(make_pr("no reference", labels=("enhancement",)))
        self.assertTrue(errors)


class NoBodyKeywordExemptionTests(unittest.TestCase):
    """The validator source contains no body-keyword exemption (AC-2)."""

    def test_validator_source_has_no_body_keyword_matching(self) -> None:
        """The retired body-keyword pattern must not reappear in the validator."""
        source = (TOOLS_DIR / "check_pr_issue_ref.py").read_text(encoding="utf-8")
        self.assertNotIn(r"\btrivial\b|\bdocumentation\b|\bdocs?\b", source)
        self.assertNotIn("re.search", source)
        self.assertNotIn("re.findall", source)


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

    def test_exempt_label_event_passes(self) -> None:
        code, _ = self.run_event({"pull_request": make_pr("no reference", labels=("small-fix",))})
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

    def run_settled_event(
        self,
        action: str,
        snapshot_body: str,
        fresh_body: str,
        snapshot_labels: tuple[str, ...] = (),
        fresh_labels: tuple[str, ...] = (),
    ) -> tuple[int, list[float]]:
        """Run main() on an event with a mocked re-fetch of the pull request.

        Args:
            action (str): GitHub event action.
            snapshot_body (str): Body in the event snapshot.
            fresh_body (str): Body returned by the mocked re-fetch.
            snapshot_labels (tuple[str, ...]): Labels in the event snapshot.
            fresh_labels (tuple[str, ...]): Labels returned by the mocked re-fetch.

        Returns:
            tuple[int, list[float]]: Exit code of main() and the requested sleeps.
        """
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            pr = make_pr(snapshot_body, labels=snapshot_labels)
            pr["number"] = 42
            event_path.write_text(json.dumps({"action": action, "pull_request": pr}), encoding="utf-8")
            env = {
                "GITHUB_EVENT_PATH": str(event_path),
                "ITEM_SETTLE_DELAY_SECONDS": "30",
                "GITHUB_TOKEN": "fake",
                "GITHUB_REPOSITORY": "owner/repo",
            }
            sleeps: list[float] = []
            fresh = make_pr(fresh_body, labels=fresh_labels)
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(time, "sleep", side_effect=lambda seconds: sleeps.append(seconds)),
                patch.object(item_event, "fetch_pull_request", return_value=fresh),
                redirect_stdout(io.StringIO()),
            ):
                code = main()
            return code, sleeps

    def test_opened_event_sleeps_and_uses_fresh_payload(self) -> None:
        """An issue reference added right after opening wins over the snapshot (AC-7)."""
        code, sleeps = self.run_settled_event("opened", "no reference", "Closes #42")
        self.assertEqual(0, code)
        self.assertEqual([30.0], sleeps)

    def test_opened_event_fresh_labels_win(self) -> None:
        """A fresh exempt label added right after opening wins over the snapshot (AC-7)."""
        code, sleeps = self.run_settled_event("opened", "no reference", "no reference", (), ("small-fix",))
        self.assertEqual(0, code)
        self.assertEqual([30.0], sleeps)

    def test_opened_event_fresh_body_can_fail(self) -> None:
        """A fresh body without reference fails even when the snapshot had one."""
        code, _ = self.run_settled_event("opened", "Closes #42", "no reference")
        self.assertEqual(1, code)

    def test_unlabeled_event_sleeps_and_uses_fresh_payload(self) -> None:
        """Unlabeled events settle and re-fetch, so a fresh label or body wins (AC-7)."""
        code, sleeps = self.run_settled_event("unlabeled", "no reference", "Closes #42")
        self.assertEqual(0, code)
        self.assertEqual([30.0], sleeps)

    def test_unlabeled_event_fresh_labels_win(self) -> None:
        """A label added right after an unlabeled event wins over the snapshot (AC-7)."""
        code, sleeps = self.run_settled_event("unlabeled", "no reference", "no reference", (), ("release",))
        self.assertEqual(0, code)
        self.assertEqual([30.0], sleeps)

    def test_snapshot_actions_validate_without_sleeping(self) -> None:
        """labeled, synchronize, and reopened validate the event snapshot without sleeping (AC-7)."""
        for action in ("labeled", "synchronize", "reopened"):
            with self.subTest(action=action):
                code, sleeps = self.run_settled_event(action, "no reference", "Closes #42")
                self.assertEqual(1, code)
                self.assertEqual([], sleeps)

    def test_labeled_event_snapshot_with_exempt_label_passes(self) -> None:
        """A labeled event validates the snapshot that already carries the new label (AC-7)."""
        code, sleeps = self.run_settled_event("labeled", "no reference", "no reference", ("documentation",), ())
        self.assertEqual(0, code)
        self.assertEqual([], sleeps)

    def test_api_failure_fails_closed(self) -> None:
        """A failing re-fetch is a blocking error (exit code 2, AC-7)."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            pr = make_pr("Closes #42")
            pr["number"] = 42
            event_path.write_text(json.dumps({"action": "opened", "pull_request": pr}), encoding="utf-8")
            env = {
                "GITHUB_EVENT_PATH": str(event_path),
                "ITEM_SETTLE_DELAY_SECONDS": "30",
                "GITHUB_TOKEN": "fake",
                "GITHUB_REPOSITORY": "owner/repo",
            }
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(time, "sleep"),
                patch.object(item_event, "fetch_pull_request", side_effect=RuntimeError("boom")),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(2, main())

    def test_configuration_failure_fails_closed(self) -> None:
        """A missing token on a settled event is a blocking error (exit code 2, AC-7)."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            pr = make_pr("Closes #42")
            pr["number"] = 42
            event_path.write_text(json.dumps({"action": "unlabeled", "pull_request": pr}), encoding="utf-8")
            env = {
                "GITHUB_EVENT_PATH": str(event_path),
                "ITEM_SETTLE_DELAY_SECONDS": "30",
                "GITHUB_REPOSITORY": "owner/repo",
            }
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(time, "sleep"),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(2, main())


if __name__ == "__main__":
    unittest.main()
