# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for the event-aware aggregate gate evaluation (EG-DEV-50, #185)."""

import io
import json
import os
import unittest
from contextlib import redirect_stdout
from typing import Any
from unittest import mock

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_aggregate_gate

PULL_REQUEST_ONLY_JOBS = frozenset({"branch-name", "ai-attribution"})


def make_needs(results: dict[str, str]) -> dict[str, Any]:
    """Build a synthetic needs context from job ID to result pairs.

    Args:
        results (dict[str, str]): Maps job IDs to GitHub job results.

    Returns:
        dict[str, Any]: Needs context in the shape of toJSON(needs).
    """
    return {job_id: {"result": result} for job_id, result in results.items()}


class ParseAllowlistTests(unittest.TestCase):
    """Allowlist parsing accepts comma-separated job IDs and defaults to empty."""

    def test_unset_allowlist_is_empty(self) -> None:
        """An unset variable yields an empty allowlist."""
        self.assertEqual(frozenset(), check_aggregate_gate.parse_allowlist(None))

    def test_blank_allowlist_is_empty(self) -> None:
        """A blank variable yields an empty allowlist."""
        self.assertEqual(frozenset(), check_aggregate_gate.parse_allowlist("  "))

    def test_job_ids_are_parsed_and_trimmed(self) -> None:
        """Comma-separated job IDs are trimmed and duplicates collapse."""
        self.assertEqual(
            frozenset({"branch-name", "ai-attribution"}),
            check_aggregate_gate.parse_allowlist("branch-name, ai-attribution,branch-name,, "),
        )


class LoadNeedsTests(unittest.TestCase):
    """Needs loading validates the toJSON(needs) shape and fails closed."""

    def test_valid_needs_are_loaded(self) -> None:
        """A JSON object with string results is returned as a dict."""
        raw = json.dumps(make_needs({"tool-tests": "success"}))
        self.assertEqual("success", check_aggregate_gate.load_needs(raw)["tool-tests"]["result"])

    def test_invalid_json_raises(self) -> None:
        """Malformed JSON raises RuntimeError (fail closed)."""
        with self.assertRaises(RuntimeError):
            check_aggregate_gate.load_needs("{")

    def test_non_object_payload_raises(self) -> None:
        """A JSON array payload raises RuntimeError."""
        with self.assertRaises(RuntimeError):
            check_aggregate_gate.load_needs("[1, 2]")

    def test_entry_without_result_raises(self) -> None:
        """An entry without a result field raises RuntimeError."""
        with self.assertRaises(RuntimeError):
            check_aggregate_gate.load_needs(json.dumps({"tool-tests": {}}))

    def test_entry_with_non_string_result_raises(self) -> None:
        """An entry with a non-string result raises RuntimeError."""
        with self.assertRaises(RuntimeError):
            check_aggregate_gate.load_needs(json.dumps({"tool-tests": {"result": 1}}))


class EvaluateGateTests(unittest.TestCase):
    """Gate evaluation is event-aware and fails closed on unexpected results."""

    def test_pull_request_with_all_success_is_green(self) -> None:
        """A pull request context with only successful jobs remains green (AG-04)."""
        needs = make_needs({"tool-tests": "success", "branch-name": "success"})
        self.assertEqual([], check_aggregate_gate.evaluate_gate(needs, "pull_request", PULL_REQUEST_ONLY_JOBS))

    def test_pull_request_with_skipped_job_fails(self) -> None:
        """A skipped required job fails the pull request gate (AG-01 negative control)."""
        needs = make_needs({"tool-tests": "success", "branch-name": "skipped"})
        self.assertEqual(
            ["branch-name=skipped"],
            check_aggregate_gate.evaluate_gate(needs, "pull_request", PULL_REQUEST_ONLY_JOBS),
        )

    def test_pull_request_with_failed_job_fails(self) -> None:
        """A failed job fails the pull request gate."""
        needs = make_needs({"tool-tests": "failure"})
        self.assertEqual(["tool-tests=failure"], check_aggregate_gate.evaluate_gate(needs, "pull_request", frozenset()))

    def test_pull_request_with_cancelled_job_fails(self) -> None:
        """A cancelled job fails the pull request gate."""
        needs = make_needs({"tool-tests": "cancelled"})
        self.assertEqual(["tool-tests=cancelled"], check_aggregate_gate.evaluate_gate(needs, "pull_request", frozenset()))

    def test_push_with_all_success_is_green(self) -> None:
        """A push context with only successful jobs remains green (AG-04)."""
        needs = make_needs({"tool-tests": "success", "branch-name": "success"})
        self.assertEqual([], check_aggregate_gate.evaluate_gate(needs, "push", PULL_REQUEST_ONLY_JOBS))

    def test_push_with_only_allowlisted_skips_is_green(self) -> None:
        """Expected pull-request-only skips keep a push run green (AG-02, AG-04)."""
        needs = make_needs({"tool-tests": "success", "branch-name": "skipped", "ai-attribution": "skipped"})
        self.assertEqual([], check_aggregate_gate.evaluate_gate(needs, "push", PULL_REQUEST_ONLY_JOBS))

    def test_push_with_unexpected_skip_fails(self) -> None:
        """A skipped job outside the allowlist fails the push gate (AG-02 negative control)."""
        needs = make_needs({"tool-tests": "skipped", "branch-name": "skipped"})
        self.assertEqual(["tool-tests=skipped"], check_aggregate_gate.evaluate_gate(needs, "push", PULL_REQUEST_ONLY_JOBS))

    def test_push_with_failed_allowlisted_job_fails(self) -> None:
        """A failed job fails the push gate even when its ID is allowlisted (AG-02)."""
        needs = make_needs({"branch-name": "failure"})
        self.assertEqual(["branch-name=failure"], check_aggregate_gate.evaluate_gate(needs, "push", PULL_REQUEST_ONLY_JOBS))

    def test_push_without_allowlist_rejects_skips(self) -> None:
        """An empty allowlist rejects every skipped job on push (EG PR Metadata shape)."""
        needs = make_needs({"pr-metadata": "skipped"})
        self.assertEqual(["pr-metadata=skipped"], check_aggregate_gate.evaluate_gate(needs, "push", frozenset()))

    def test_unknown_event_raises(self) -> None:
        """An unknown event name raises RuntimeError (fail closed)."""
        with self.assertRaises(RuntimeError):
            check_aggregate_gate.evaluate_gate(make_needs({}), "workflow_dispatch", frozenset())


class MainTests(unittest.TestCase):
    """The CLI maps environment configuration to exit codes 0, 1, and 2."""

    def run_main(self, environment: dict[str, str]) -> tuple[int, str]:
        """Run main() with a synthetic environment and capture its output.

        Args:
            environment (dict[str, str]): Environment variables for the run.

        Returns:
            tuple[int, str]: Exit code and captured standard output.
        """
        output = io.StringIO()
        with mock.patch.dict(os.environ, environment, clear=True), redirect_stdout(output):
            exit_code = check_aggregate_gate.main()
        return exit_code, output.getvalue()

    def test_missing_event_name_returns_usage_error(self) -> None:
        """A missing EVENT_NAME returns exit code 2."""
        exit_code, _ = self.run_main({"NEEDS_JSON": "{}"})
        self.assertEqual(2, exit_code)

    def test_missing_needs_json_returns_usage_error(self) -> None:
        """A missing NEEDS_JSON returns exit code 2."""
        exit_code, _ = self.run_main({"EVENT_NAME": "push"})
        self.assertEqual(2, exit_code)

    def test_malformed_needs_json_returns_config_error(self) -> None:
        """A malformed needs context returns exit code 2 (fail closed)."""
        exit_code, _ = self.run_main({"EVENT_NAME": "push", "NEEDS_JSON": "{"})
        self.assertEqual(2, exit_code)

    def test_unknown_event_returns_config_error(self) -> None:
        """An unknown event name returns exit code 2 (fail closed)."""
        exit_code, _ = self.run_main({"EVENT_NAME": "workflow_dispatch", "NEEDS_JSON": "{}"})
        self.assertEqual(2, exit_code)

    def test_violations_return_exit_code_one(self) -> None:
        """Gate violations return exit code 1 and name the jobs."""
        needs = json.dumps(make_needs({"tool-tests": "success", "branch-name": "skipped"}))
        exit_code, output = self.run_main({"EVENT_NAME": "pull_request", "NEEDS_JSON": needs})
        self.assertEqual(1, exit_code)
        self.assertIn("branch-name=skipped", output)

    def test_green_gate_returns_exit_code_zero(self) -> None:
        """A green gate returns exit code 0."""
        needs = json.dumps(make_needs({"tool-tests": "success", "branch-name": "skipped"}))
        environment = {
            "EVENT_NAME": "push",
            "NEEDS_JSON": needs,
            "PR_ONLY_JOB_IDS": "branch-name",
        }
        exit_code, _ = self.run_main(environment)
        self.assertEqual(0, exit_code)


if __name__ == "__main__":
    unittest.main()
