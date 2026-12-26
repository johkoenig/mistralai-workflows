# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for item metadata validation (EG-DEV-31, #160, #161)."""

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
from check_item_metadata import main, validate_issue, validate_labels


def make_issue(issue_type: str | None, labels: tuple[str, ...]) -> dict[str, object]:
    """Build a synthetic GitHub issue payload with the supplied metadata.

    Args:
        issue_type (str | None): Native issue type name, or None for a missing type.
        labels (tuple[str, ...]): Label names to attach to the issue.

    Returns:
        dict[str, object]: Synthetic payload with `type` and `labels` keys.
    """
    return {
        "type": {"name": issue_type} if issue_type else None,
        "labels": [{"name": label} for label in labels],
    }


def make_pr(labels: tuple[str, ...], body: str = "Closes #1") -> dict[str, object]:
    """Build a synthetic pull request payload.

    Args:
        labels (tuple[str, ...]): Label names to attach to the pull request.
        body (str): Pull request body text.

    Returns:
        dict[str, object]: Synthetic payload with labels and body keys.
    """
    return {"labels": [{"name": label} for label in labels], "body": body, "user": {"login": "johkoenig"}}


class IssueMetadataTests(unittest.TestCase):
    """Cover independent native types and arbitrary labels plus malformed metadata."""

    def test_valid_metadata_variants(self) -> None:
        """Any label except needs-triage satisfies the label requirement."""
        variants = (
            ("Bug", ("bug", "ci")),
            ("Feature", ("feature",)),
            ("Task", ("area/api",)),
            ("Task", ("dependencies",)),
            ("Task", ("documentation",)),
        )
        for issue_type, labels in variants:
            with self.subTest(issue_type=issue_type, labels=labels):
                self.assertEqual([], validate_issue(make_issue(issue_type, labels)))

    def test_missing_or_unknown_native_type_fails(self) -> None:
        """A missing type and a type outside the contract both fail."""
        for issue_type in (None, "Other"):
            with self.subTest(issue_type=issue_type):
                errors = validate_issue(make_issue(issue_type, ("bug",)))
                self.assertTrue(any("native issue type" in error for error in errors))

    def test_label_is_required_independently(self) -> None:
        """A native type alone does not satisfy the label requirement."""
        errors = validate_issue(make_issue("Task", ()))
        self.assertTrue(any("label" in error for error in errors))

    def test_needs_triage_label_does_not_count(self) -> None:
        """Only the triage marker does not satisfy the label requirement."""
        errors = validate_issue(make_issue("Task", ("needs-triage",)))
        self.assertTrue(any("label" in error for error in errors))

    def test_pull_request_requires_labels_but_no_native_type(self) -> None:
        """Pull requests require a label and do not require a native type."""
        self.assertEqual([], validate_labels(make_pr(("enhancement",))))
        errors = validate_labels(make_pr(()))
        self.assertTrue(any("label" in error for error in errors))

    def test_needs_triage_pull_request_label_does_not_count(self) -> None:
        """A pull request carrying only needs-triage fails the label requirement."""
        errors = validate_labels(make_pr(("needs-triage",)))
        self.assertTrue(any("label" in error for error in errors))

    def test_dependabot_pull_request_labels_pass(self) -> None:
        """Automated dependency updates carry the dependencies label (EG-DEV-31)."""
        self.assertEqual([], validate_labels(make_pr(("dependencies", "github_actions"))))

    def test_main_accepts_a_dependabot_pull_request_event(self) -> None:
        """The workflow entry point accepts dependabot pull request labels."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            payload = {"pull_request": make_pr(("dependencies", "github_actions"))}
            event_path.write_text(json.dumps(payload), encoding="utf-8")
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}, clear=True), redirect_stdout(io.StringIO()):
                self.assertEqual(0, main())

    def test_main_validates_the_event_issue(self) -> None:
        """The workflow entry point reads and validates the event issue."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event_path.write_text(json.dumps({"issue": make_issue("Feature", ("enhancement",))}), encoding="utf-8")
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}, clear=True), redirect_stdout(io.StringIO()):
                self.assertEqual(0, main())

    def test_main_validates_a_pull_request_event(self) -> None:
        """The workflow entry point also validates pull request labels."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event_path.write_text(json.dumps({"pull_request": make_pr(("enhancement",))}), encoding="utf-8")
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}, clear=True), redirect_stdout(io.StringIO()):
                self.assertEqual(0, main())

    def test_main_requires_event_path(self) -> None:
        """The metadata CLI reports a missing event path as not executed."""
        with patch.dict(os.environ, {}, clear=True), redirect_stdout(io.StringIO()):
            self.assertEqual(2, main())

    def test_main_rejects_malformed_event(self) -> None:
        """Malformed JSON produces a sanitized error and a nonzero status."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event_path.write_text("{", encoding="utf-8")
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}, clear=True), redirect_stdout(io.StringIO()):
                self.assertEqual(2, main())

    def test_main_rejects_event_without_subject(self) -> None:
        """An event without an issue or pull request is rejected."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event_path.write_text("{}", encoding="utf-8")
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}, clear=True), redirect_stdout(io.StringIO()):
                self.assertEqual(2, main())

    def test_main_reports_invalid_metadata(self) -> None:
        """Invalid issue metadata is printed as a structured validation error."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event_path.write_text(json.dumps({"issue": make_issue("Task", ())}), encoding="utf-8")
            output = io.StringIO()
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}, clear=True), redirect_stdout(output):
                self.assertEqual(1, main())
            self.assertIn("label", output.getvalue())


class SettlingTests(unittest.TestCase):
    """Opened and unlabeled pull request events are settled and re-fetched before validation."""

    def run_settled_main(self, action: str, snapshot_labels: tuple[str, ...], fresh_labels: tuple[str, ...]) -> tuple[int, list[float]]:
        """Run main() on an opened event with a mocked re-fetch.

        Args:
            action (str): GitHub event action.
            snapshot_labels (tuple[str, ...]): Labels in the event snapshot.
            fresh_labels (tuple[str, ...]): Labels returned by the mocked re-fetch.

        Returns:
            tuple[int, list[float]]: Exit code of main() and the requested sleeps.
        """
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event = {"action": action, "pull_request": dict(make_pr(snapshot_labels), number=42)}
            event_path.write_text(json.dumps(event), encoding="utf-8")
            env = {
                "GITHUB_EVENT_PATH": str(event_path),
                "ITEM_SETTLE_DELAY_SECONDS": "30",
                "GITHUB_TOKEN": "fake",
                "GITHUB_REPOSITORY": "owner/repo",
            }
            sleeps: list[float] = []
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(time, "sleep", side_effect=lambda seconds: sleeps.append(seconds)),
                patch.object(item_event, "fetch_pull_request", return_value=make_pr(fresh_labels)),
                redirect_stdout(io.StringIO()),
            ):
                code = main()
            return code, sleeps

    def test_opened_event_uses_fresh_labels(self) -> None:
        """Labels set right after opening win over the empty snapshot."""
        code, sleeps = self.run_settled_main("opened", (), ("bug",))
        self.assertEqual(0, code)
        self.assertEqual([30.0], sleeps)

    def test_opened_event_fresh_snapshot_can_fail(self) -> None:
        """A fresh payload without labels fails even when the snapshot had labels."""
        code, _ = self.run_settled_main("opened", ("bug",), ())
        self.assertEqual(1, code)

    def test_unlabeled_event_uses_fresh_labels(self) -> None:
        """Labels set right after an unlabeled event win over the snapshot."""
        code, sleeps = self.run_settled_main("unlabeled", (), ("bug",))
        self.assertEqual(0, code)
        self.assertEqual([30.0], sleeps)

    def test_other_actions_skip_settling(self) -> None:
        """Non-settled actions validate the snapshot without sleeping."""
        for action in ("synchronize", "labeled"):
            with self.subTest(action=action):
                code, sleeps = self.run_settled_main(action, ("bug",), ())
                self.assertEqual(0, code)
                self.assertEqual([], sleeps)

    def test_api_failure_fails_closed(self) -> None:
        """A failing re-fetch is a blocking configuration error, not a pass."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event = {"action": "opened", "pull_request": dict(make_pr(()), number=42)}
            event_path.write_text(json.dumps(event), encoding="utf-8")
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


if __name__ == "__main__":
    unittest.main()
