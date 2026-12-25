# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for native issue type and label validation."""

import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
from check_issue_metadata import PR_TYPE_LABELS, main, validate_issue, validate_labels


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


class IssueMetadataTests(unittest.TestCase):
    """Cover independent native types and labels plus malformed metadata."""

    def test_valid_metadata_variants(self) -> None:
        """Bug, Feature, documentation Task, and non-documentation Task pass."""
        variants = (
            ("Bug", ("bug", "ci")),
            ("Feature", ("enhancement", "dependencies")),
            ("Task", ("documentation",)),
            ("Task", ("enhancement", "testing")),
            ("Task", ("question",)),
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

    def test_type_label_is_required_independently(self) -> None:
        """An area label alone does not satisfy the type-label requirement."""
        errors = validate_issue(make_issue("Task", ("testing",)))
        self.assertTrue(any("type label" in error for error in errors))

    def test_pull_request_requires_labels_but_no_native_type(self) -> None:
        """Pull requests require a type label and do not require a native type."""
        self.assertEqual([], validate_labels({"labels": [{"name": "enhancement"}]}, PR_TYPE_LABELS))
        errors = validate_labels({"labels": [{"name": "ci"}]}, PR_TYPE_LABELS)
        self.assertTrue(any("type label" in error for error in errors))

    def test_dependabot_pull_request_labels_pass(self) -> None:
        """Automated dependency updates carry the dependencies label (EG-DEV-31)."""
        payload: dict[str, object] = {"labels": [{"name": "dependencies"}, {"name": "github_actions"}]}
        self.assertEqual([], validate_labels(payload, PR_TYPE_LABELS))

    def test_issues_remain_strict_about_the_dependencies_label(self) -> None:
        """The dependencies label alone does not satisfy the issue type-label requirement."""
        errors = validate_issue(make_issue("Task", ("dependencies",)))
        self.assertTrue(any("type label" in error for error in errors))

    def test_main_accepts_a_dependabot_pull_request_event(self) -> None:
        """The workflow entry point accepts dependabot pull request labels."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            payload = {"pull_request": {"labels": [{"name": "dependencies"}, {"name": "github_actions"}]}}
            event_path.write_text(json.dumps(payload), encoding="utf-8")
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}), redirect_stdout(io.StringIO()):
                self.assertEqual(0, main())

    def test_main_validates_the_event_payload(self) -> None:
        """The workflow entry point reads and validates the event issue."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event_path.write_text(json.dumps({"issue": make_issue("Feature", ("enhancement",))}), encoding="utf-8")
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}), redirect_stdout(io.StringIO()):
                self.assertEqual(0, main())

    def test_main_validates_a_pull_request_event(self) -> None:
        """The workflow entry point also validates pull request labels."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event_path.write_text(json.dumps({"pull_request": {"labels": [{"name": "enhancement"}]}}), encoding="utf-8")
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}), redirect_stdout(io.StringIO()):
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
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}), redirect_stdout(io.StringIO()):
                self.assertEqual(2, main())

    def test_main_rejects_event_without_subject(self) -> None:
        """An event without an issue or pull request is rejected."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event_path.write_text("{}", encoding="utf-8")
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}), redirect_stdout(io.StringIO()):
                self.assertEqual(2, main())

    def test_main_reports_invalid_metadata(self) -> None:
        """Invalid issue metadata is printed as a structured validation error."""
        with TemporaryDirectory() as directory:
            event_path = Path(directory) / "event.json"
            event_path.write_text(json.dumps({"issue": make_issue("Task", ("testing",))}), encoding="utf-8")
            output = io.StringIO()
            with patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}), redirect_stdout(output):
                self.assertEqual(1, main())
            self.assertIn("type label", output.getvalue())


if __name__ == "__main__":
    unittest.main()
