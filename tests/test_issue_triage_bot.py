# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for the issue triage bot (EG-DEV-31, #161, #166)."""

import io
import json
import os
import time
import unittest
from contextlib import redirect_stdout
from typing import Any
from unittest.mock import mock_open, patch

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import issue_triage_bot


def make_issue(labels: list[str], native_type: str | None = None, number: int = 42) -> dict[str, Any]:
    """Build a synthetic issue payload.

    Args:
        labels (list[str]): Names of the labels attached to the issue.
        native_type (str | None): Name of the native issue type, or None when unset.
        number (int): Issue number used in API paths.

    Returns:
        dict[str, Any]: Issue payload in the shape the GitHub API returns.
    """
    issue: dict[str, Any] = {"number": number, "labels": [{"name": name} for name in labels]}
    if native_type is not None:
        issue["type"] = {"name": native_type}
    return issue


def make_comment(comment_id: int, login: str, body: str) -> dict[str, Any]:
    """Build a synthetic issue comment payload.

    Args:
        comment_id (int): Comment identifier used in API paths.
        login (str): Login of the comment author.
        body (str): Comment body text.

    Returns:
        dict[str, Any]: Comment payload in the shape the GitHub API returns.
    """
    return {"id": comment_id, "user": {"login": login}, "body": body}


class PlanTests(unittest.TestCase):
    """Exercise the triage decision logic with synthetic issue payloads."""

    def test_complete_issue_without_triage_label_is_noop(self) -> None:
        """Complete metadata needs no action."""
        issue = make_issue(["bug"], "Bug")
        self.assertEqual(("none", False), issue_triage_bot.plan(issue))

    def test_incomplete_issue_gets_label_and_comment(self) -> None:
        """An untriaged issue is labeled and commented exactly once."""
        issue = make_issue([])
        self.assertEqual(("add", True), issue_triage_bot.plan(issue))

    def test_complete_issue_removes_triage_label(self) -> None:
        """Once metadata is complete, the triage label is removed."""
        issue = make_issue(["needs-triage", "enhancement"], "Feature")
        self.assertEqual(("remove", False), issue_triage_bot.plan(issue))

    def test_incomplete_but_marked_issue_is_noop(self) -> None:
        """Repeated events do not spam comments or duplicate labels."""
        issue = make_issue(["needs-triage"])
        self.assertEqual(("none", False), issue_triage_bot.plan(issue))

    def test_label_without_native_type_is_incomplete(self) -> None:
        """A label alone does not satisfy EG-DEV-31."""
        issue = make_issue(["bug"])
        self.assertEqual(("add", True), issue_triage_bot.plan(issue))

    def test_native_type_without_other_label_is_incomplete(self) -> None:
        """A native type with only the triage marker does not satisfy EG-DEV-31."""
        issue = make_issue(["needs-triage"], "Task")
        self.assertFalse(issue_triage_bot.metadata_complete(issue))
        self.assertEqual(("none", False), issue_triage_bot.plan(issue))

    def test_arbitrary_labels_count_as_complete(self) -> None:
        """Any label except needs-triage counts, including repo-specific ones."""
        for labels, native_type in ((["area/api"], "Task"), (["feature"], "Feature"), (["dependencies"], "Task")):
            with self.subTest(labels=labels, native_type=native_type):
                issue = make_issue(labels, native_type)
                self.assertTrue(issue_triage_bot.metadata_complete(issue))
                self.assertEqual(("none", False), issue_triage_bot.plan(issue))


class MainTests(unittest.TestCase):
    """Exercise the entry point with a stale payload and a mocked API re-fetch."""

    def run_main(
        self,
        current_issue: dict[str, Any],
        payload_issue: dict[str, Any] | None = None,
        api_side_effect: Exception | None = None,
        env_extra: dict[str, str] | None = None,
        action: str = "opened",
        comments: list[dict[str, Any]] | None = None,
    ) -> tuple[int, str, list[tuple[str, str, Any]], list[float]]:
        """Run main() with an event snapshot and a mocked API re-fetch.

        The event payload may deliberately disagree with current_issue to prove
        the re-fetch wins.

        Args:
            current_issue (dict[str, Any]): Issue state returned by the mocked API re-fetch.
            payload_issue (dict[str, Any] | None): Issue snapshot inside the event
                payload, or None to reuse current_issue.
            api_side_effect (Exception | None): Exception raised by every mocked API
                call, or None for normal responses.
            env_extra (dict[str, str] | None): Extra environment variables for the run.
            action (str): GitHub event action stored in the event payload.
            comments (list[dict[str, Any]] | None): Comments returned by the mocked
                comment listing, or None for an empty list.

        Returns:
            tuple[int, str, list[tuple[str, str, Any]], list[float]]: (status, output,
                api_calls, sleeps) where api_calls holds (method, path, payload)
                tuples and sleeps holds the requested delay values.
        """
        payload_issue = payload_issue or current_issue
        event = json.dumps({"action": action, "issue": payload_issue})
        calls: list[tuple[str, str, Any]] = []
        sleeps: list[float] = []

        def fake_api(
            method: str, path: str, token: str, repo: str, payload: dict[str, Any] | None = None
        ) -> object | None:
            calls.append((method, path, payload))
            if api_side_effect is not None:
                raise api_side_effect
            if method == "GET" and path == f"/issues/{current_issue['number']}":
                return current_issue
            if method == "GET" and path.startswith(f"/issues/{current_issue['number']}/comments"):
                return comments if comments is not None else []
            return None

        env = {
            "GITHUB_TOKEN": "fake",
            "GITHUB_REPOSITORY": "owner/repo",
            "GITHUB_EVENT_PATH": "event.json",
        }
        if env_extra:
            env.update(env_extra)
        output = io.StringIO()
        with (
            patch.dict(os.environ, env),
            patch("builtins.open", mock_open(read_data=event)),
            patch.object(issue_triage_bot, "api", side_effect=fake_api),
            patch.object(time, "sleep", side_effect=lambda seconds: sleeps.append(seconds)),
            redirect_stdout(output),
        ):
            status = issue_triage_bot.main()
        return status, output.getvalue(), calls, sleeps

    def test_missing_token_fails_with_permission_message(self) -> None:
        """A missing token is a configuration error and fails with guidance."""
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), redirect_stdout(output):
            status = issue_triage_bot.main()
        self.assertEqual(2, status)
        self.assertIn("issues: write", output.getvalue())

    def test_invalid_delay_fails_config(self) -> None:
        """A non-numeric delay is a configuration error."""
        status, output, _, _ = self.run_main(make_issue([]), env_extra={"TRIAGE_DELAY_SECONDS": "abc"})
        self.assertEqual(2, status)
        self.assertIn("TRIAGE_DELAY_SECONDS", output)

    def test_negative_delay_fails_config(self) -> None:
        """A negative delay is a configuration error."""
        status, output, _, _ = self.run_main(make_issue([]), env_extra={"TRIAGE_DELAY_SECONDS": "-5"})
        self.assertEqual(2, status)
        self.assertIn("TRIAGE_DELAY_SECONDS", output)

    def test_delay_sleeps_before_refetch_on_opened(self) -> None:
        """The configured delay is slept before the current state is fetched on opened."""
        status, _, calls, sleeps = self.run_main(
            make_issue(["bug"], "Bug"), env_extra={"TRIAGE_DELAY_SECONDS": "30"}
        )
        self.assertEqual(0, status)
        self.assertEqual([30.0], sleeps)
        self.assertEqual("GET", calls[0][0])

    def test_delay_applies_to_unlabeled_and_untyped(self) -> None:
        """Removal events keep the delay because metadata may be re-set immediately."""
        for action in ("unlabeled", "untyped"):
            with self.subTest(action=action):
                _, _, _, sleeps = self.run_main(
                    make_issue(["bug"], "Bug"), env_extra={"TRIAGE_DELAY_SECONDS": "30"}, action=action
                )
                self.assertEqual([30.0], sleeps)

    def test_delay_skips_for_current_state_events(self) -> None:
        """labeled, edited, and typed events are already current and skip the delay."""
        for action in ("labeled", "edited", "typed"):
            with self.subTest(action=action):
                _, _, calls, sleeps = self.run_main(
                    make_issue(["bug"], "Bug"), env_extra={"TRIAGE_DELAY_SECONDS": "30"}, action=action
                )
                self.assertEqual([], sleeps)
                self.assertEqual(["GET"], [call[0] for call in calls])

    def test_add_flow_labels_and_comments(self) -> None:
        """An untriaged issue triggers label creation, label add, and comment."""
        status, output, calls, _ = self.run_main(make_issue([]))
        self.assertEqual(0, status)
        self.assertEqual(["GET", "POST", "POST", "POST"], [call[0] for call in calls])
        self.assertEqual("/labels", calls[1][1])
        self.assertEqual("/issues/42/labels", calls[2][1])
        self.assertEqual("/issues/42/comments", calls[3][1])
        self.assertIn("needs-triage", output)

    def test_add_flow_comment_contains_marker(self) -> None:
        """A new guidance comment carries the invisible triage marker (#166)."""
        _, _, calls, _ = self.run_main(make_issue([]))
        comment_call = next(call for call in calls if call[1] == "/issues/42/comments")
        body = comment_call[2]["body"]
        self.assertIn(issue_triage_bot.MARKER, body)

    def test_remove_flow_deletes_label_without_comment(self) -> None:
        """A completed issue only loses the triage label when no marked comment exists."""
        status, _, calls, _ = self.run_main(make_issue(["needs-triage", "bug"], "Bug"))
        self.assertEqual(0, status)
        self.assertEqual(
            [
                ("GET", "/issues/42", None),
                ("GET", "/issues/42/comments?per_page=100", None),
                ("DELETE", "/issues/42/labels/needs-triage", None),
            ],
            calls,
        )

    def test_remove_flow_rewrites_marked_comment_before_label_deletion(self) -> None:
        """A marked guidance comment is rewritten to the completion notice first (#166)."""
        comments = [
            make_comment(1, "github-actions[bot]", "guidance text\n" + issue_triage_bot.MARKER),
            make_comment(2, "johkoenig", "a human comment"),
            make_comment(3, "github-actions[bot]", "historical guidance without marker"),
        ]
        status, _, calls, _ = self.run_main(make_issue(["needs-triage", "bug"], "Bug"), comments=comments)
        self.assertEqual(0, status)
        methods = [call[0] for call in calls]
        self.assertEqual(["GET", "GET", "PATCH", "DELETE"], methods)
        patch_call = next(call for call in calls if call[0] == "PATCH")
        self.assertEqual("/issues/comments/1", patch_call[1])
        self.assertEqual(issue_triage_bot.COMPLETION_COMMENT, patch_call[2]["body"])
        self.assertNotIn(issue_triage_bot.MARKER, patch_call[2]["body"])
        self.assertEqual("DELETE", calls[-1][0])

    def test_remove_flow_ignores_historical_comments(self) -> None:
        """Comments without marker stay untouched (no migration, #166)."""
        comments = [make_comment(1, "github-actions[bot]", "historical guidance without marker")]
        status, _, calls, _ = self.run_main(make_issue(["needs-triage", "bug"], "Bug"), comments=comments)
        self.assertEqual(0, status)
        self.assertNotIn("PATCH", [call[0] for call in calls])
        self.assertEqual("DELETE", calls[-1][0])

    def test_retry_after_partial_run_only_deletes_label(self) -> None:
        """A retry after a partial run finds no marked comment and only deletes the label (#166)."""
        status, _, calls, _ = self.run_main(make_issue(["needs-triage", "bug"], "Bug"), comments=[])
        self.assertEqual(0, status)
        self.assertNotIn("PATCH", [call[0] for call in calls])
        self.assertEqual("DELETE", calls[-1][0])

    def test_noop_flow_only_refetches(self) -> None:
        """A complete unmarked issue triggers only the state re-fetch."""
        status, output, calls, _ = self.run_main(make_issue(["bug"], "Bug"))
        self.assertEqual(0, status)
        self.assertEqual([("GET", "/issues/42", None)], calls)
        self.assertIn("nothing to do", output)

    def test_stale_payload_is_ignored(self) -> None:
        """An incomplete snapshot must not stamp a now-complete issue."""
        status, output, calls, _ = self.run_main(
            current_issue=make_issue(["bug"], "Bug"),
            payload_issue=make_issue([]),
        )
        self.assertEqual(0, status)
        self.assertEqual([("GET", "/issues/42", None)], calls)
        self.assertIn("nothing to do", output)

    def test_refetch_state_wins_for_add(self) -> None:
        """A complete snapshot must not suppress a now-incomplete issue."""
        status, _, calls, _ = self.run_main(
            current_issue=make_issue([]),
            payload_issue=make_issue(["bug"], "Bug"),
        )
        self.assertEqual(0, status)
        self.assertEqual(["GET", "POST", "POST", "POST"], [call[0] for call in calls])

    def test_api_error_never_fails_the_run(self) -> None:
        """API errors produce a warning but exit code 0 (no failure emails)."""
        status, output, _, _ = self.run_main(make_issue([]), api_side_effect=RuntimeError("boom"))
        self.assertEqual(0, status)
        self.assertIn("WARNING", output)


if __name__ == "__main__":
    unittest.main()
