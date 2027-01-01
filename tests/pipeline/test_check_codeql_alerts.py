# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Contract tests for the CodeQL alert gate script (issue #332, CQ-01..CQ-03).

The gate script lives in .github/scripts (not importable as a package), so this
module puts that directory on sys.path and imports it as a top-level module,
the same way the CI gate invokes it. All GitHub API calls are faked; no test
touches the network.
"""

import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / ".github" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_codeql_alerts  # noqa: E402

HEAD_SHA = "1" * 40
MERGE_SHA = "2" * 40
REPOSITORY = "octocat/example"
PR_NUMBER = "7"

GATE_ENV_KEYS = {
    "REPOSITORY",
    "GITHUB_TOKEN",
    "GITHUB_EVENT_NAME",
    "PR_NUMBER",
    "MERGE_SHA",
    "HEAD_REPOSITORY",
    "CODEQL_GATE_TIMEOUT_SECONDS",
    "CODEQL_GATE_POLL_SECONDS",
}


def make_analysis(analysis_id: int, commit_sha: str = MERGE_SHA, error: str = "") -> dict[str, Any]:
    """Build a synthetic code-scanning analysis item.

    Args:
        analysis_id (int): The analysis ID.
        commit_sha (str): The analyzed commit SHA.
        error (str): The upload error text (empty means clean upload).

    Returns:
        dict[str, Any]: The synthetic analysis item.
    """
    return {
        "id": analysis_id,
        "ref": f"refs/pull/{PR_NUMBER}/merge",
        "commit_sha": commit_sha,
        "category": "/language:python",
        "error": error,
    }


def make_alert(rule_id: str, severity: str, score: str | None) -> dict[str, Any]:
    """Build a synthetic open code-scanning alert.

    Args:
        rule_id (str): The rule ID.
        severity (str): The rule severity band.
        score (str | None): The security severity score, if any.

    Returns:
        dict[str, Any]: The synthetic alert.
    """
    return {
        "rule": {"id": rule_id, "severity": severity, "security_severity": score},
        "most_recent_instance": {"location": {"path": "src/example.py"}},
    }


def gate_env(**overrides: str) -> dict[str, str]:
    """Return a complete hermetic environment for the gate script.

    Args:
        **overrides (str): Environment values to override.

    Returns:
        dict[str, str]: The full gate environment.
    """
    env = {
        "REPOSITORY": REPOSITORY,
        "GITHUB_TOKEN": "dummy-token",
        "GITHUB_EVENT_NAME": "pull_request",
        "PR_NUMBER": PR_NUMBER,
        "MERGE_SHA": MERGE_SHA,
        "HEAD_REPOSITORY": REPOSITORY,
        "CODEQL_GATE_TIMEOUT_SECONDS": "0",
        "CODEQL_GATE_POLL_SECONDS": "0",
    }
    env.update(overrides)
    return env


class GateTestCase(unittest.TestCase):
    """Base class running main() with a faked GitHub API."""

    def run_gate(
        self,
        env: dict[str, str],
        api_responses: list[Any],
        argv: list[str] | None = None,
    ) -> tuple[int, str, str, mock.MagicMock]:
        """Run main() with a faked api_get and capture exit code and output.

        Args:
            env (dict[str, str]): The hermetic gate environment.
            api_responses (list[Any]): Consecutive api_get return values or exceptions.
            argv (list[str] | None): The argv to patch (default: script plus head SHA).

        Returns:
            tuple[int, str, str, mock.MagicMock]: Exit code, stdout, stderr, the api_get mock.
        """
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            mock.patch.object(sys, "argv", argv or ["check_codeql_alerts.py", HEAD_SHA]),
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(check_codeql_alerts, "api_get") as api_get,
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            api_get.side_effect = api_responses
            exit_code = check_codeql_alerts.main()
        return exit_code, stdout.getvalue(), stderr.getvalue(), api_get


class MissingInputTests(GateTestCase):
    """CQ-01: missing input fails closed instead of skipping."""

    def test_missing_repository_exits_nonzero(self) -> None:
        """A run without REPOSITORY exits 2 and never prints 'skipping'."""
        env = gate_env()
        del env["REPOSITORY"]
        exit_code, stdout, stderr, _ = self.run_gate(env, [])
        self.assertEqual(2, exit_code)
        self.assertNotIn("skipping", stdout + stderr)
        self.assertIn("failing closed", stderr)

    def test_missing_token_exits_nonzero(self) -> None:
        """A run without GITHUB_TOKEN exits 2."""
        env = gate_env()
        del env["GITHUB_TOKEN"]
        exit_code, _, _, _ = self.run_gate(env, [])
        self.assertEqual(2, exit_code)

    def test_missing_head_sha_exits_nonzero(self) -> None:
        """A run without the head SHA argument exits 2."""
        exit_code, _, _, _ = self.run_gate(gate_env(), [], argv=["check_codeql_alerts.py"])
        self.assertEqual(2, exit_code)

    def test_missing_pr_context_exits_nonzero(self) -> None:
        """A pull_request run without MERGE_SHA exits 2."""
        env = gate_env()
        del env["MERGE_SHA"]
        exit_code, _, _, _ = self.run_gate(env, [])
        self.assertEqual(2, exit_code)

    def test_non_pull_request_event_exits_nonzero(self) -> None:
        """A non-pull_request event exits 2 (the step is PR-scoped)."""
        exit_code, _, _, _ = self.run_gate(gate_env(GITHUB_EVENT_NAME="push"), [])
        self.assertEqual(2, exit_code)

    def test_invalid_timeout_env_exits_nonzero(self) -> None:
        """A non-integer wait budget exits 2."""
        exit_code, _, _, _ = self.run_gate(gate_env(CODEQL_GATE_TIMEOUT_SECONDS="abc"), [])
        self.assertEqual(2, exit_code)


class SubprocessNegativeControlTests(unittest.TestCase):
    """CQ-01: real script runs without input exit non-zero (no network involved)."""

    def run_script(self, extra_env: dict[str, str], argv: list[str]) -> subprocess.CompletedProcess[str]:
        """Run the gate script as a subprocess with a cleaned environment.

        Args:
            extra_env (dict[str, str]): Environment values to set.
            argv (list[str]): The command line arguments after the script path.

        Returns:
            subprocess.CompletedProcess[str]: The finished process.
        """
        env = {key: value for key, value in os.environ.items() if key not in GATE_ENV_KEYS}
        env.update(extra_env)
        return subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "check_codeql_alerts.py"), *argv],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_run_without_repository_exits_nonzero(self) -> None:
        """The real script exits non-zero without REPOSITORY instead of skipping."""
        result = self.run_script(
            {
                "GITHUB_EVENT_NAME": "pull_request",
                "GITHUB_TOKEN": "dummy-token",
                "PR_NUMBER": PR_NUMBER,
                "MERGE_SHA": MERGE_SHA,
                "HEAD_REPOSITORY": REPOSITORY,
            },
            [HEAD_SHA],
        )
        self.assertNotEqual(0, result.returncode)
        self.assertNotIn("skipping", result.stdout + result.stderr)
        self.assertIn("failing closed", result.stderr)

    def test_run_without_pull_request_event_exits_nonzero(self) -> None:
        """The real script exits non-zero when the event is not a pull_request."""
        result = self.run_script(
            {
                "REPOSITORY": REPOSITORY,
                "GITHUB_TOKEN": "dummy-token",
                "PR_NUMBER": PR_NUMBER,
                "MERGE_SHA": MERGE_SHA,
                "HEAD_REPOSITORY": REPOSITORY,
            },
            [HEAD_SHA],
        )
        self.assertNotEqual(0, result.returncode)


class MissingAnalysisTests(GateTestCase):
    """CQ-02: the gate fails closed when no completed analysis exists."""

    def test_empty_analyses_fail_closed_on_same_repo_pr(self) -> None:
        """An empty analyses response exits 1 on a same-repository PR."""
        exit_code, _, stderr, _ = self.run_gate(gate_env(), [[]])
        self.assertEqual(1, exit_code)
        self.assertIn("failing closed", stderr)

    def test_stale_analysis_for_other_commit_fails_closed(self) -> None:
        """An analysis of an older merge commit does not satisfy the gate."""
        analyses = [make_analysis(1, commit_sha="3" * 40)]
        exit_code, _, _, _ = self.run_gate(gate_env(), [analyses])
        self.assertEqual(1, exit_code)

    def test_analysis_with_upload_error_fails_closed(self) -> None:
        """An analysis with an upload error is not a completed analysis."""
        analyses = [make_analysis(1, error="upload failed")]
        exit_code, _, _, _ = self.run_gate(gate_env(), [analyses])
        self.assertEqual(1, exit_code)

    def test_api_failure_fails_closed(self) -> None:
        """An API error exits 1 instead of passing."""
        exit_code, _, stderr, _ = self.run_gate(gate_env(), [RuntimeError("boom")])
        self.assertEqual(1, exit_code)
        self.assertIn("failing closed", stderr)

    def test_fork_pr_passes_with_note_and_no_api_call(self) -> None:
        """A fork PR passes with an explicit note and never calls the API."""
        env = gate_env(HEAD_REPOSITORY="fork/example")
        stdout = io.StringIO()
        with (
            mock.patch.object(sys, "argv", ["check_codeql_alerts.py", HEAD_SHA]),
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(check_codeql_alerts, "api_get") as api_get,
            redirect_stdout(stdout),
        ):
            exit_code = check_codeql_alerts.main()
        self.assertEqual(0, exit_code)
        api_get.assert_not_called()
        self.assertIn("fork pull request", stdout.getvalue())

    def test_waits_until_the_analysis_appears(self) -> None:
        """The poll loop keeps waiting while the budget lasts."""
        env = gate_env(CODEQL_GATE_TIMEOUT_SECONDS="600", CODEQL_GATE_POLL_SECONDS="0")
        exit_code, stdout, _, api_get = self.run_gate(env, [[], [make_analysis(5)], []])
        self.assertEqual(0, exit_code)
        self.assertEqual(3, api_get.call_count)
        self.assertIn("none high/critical", stdout)


class BlockingAlertTests(GateTestCase):
    """CQ-03: blocking alerts fail, clean analyses pass."""

    def test_high_severity_alert_fails(self) -> None:
        """An open high alert exits 1 and is listed."""
        exit_code, stdout, _, _ = self.run_gate(
            gate_env(), [[make_analysis(5)], [make_alert("py/rule", "high", "7.5")]]
        )
        self.assertEqual(1, exit_code)
        self.assertIn("py/rule", stdout)

    def test_critical_severity_alert_fails(self) -> None:
        """An open critical alert exits 1."""
        exit_code, _, _, _ = self.run_gate(
            gate_env(), [[make_analysis(5)], [make_alert("py/rule", "critical", "9.1")]]
        )
        self.assertEqual(1, exit_code)

    def test_score_at_least_9_fails_even_with_lower_severity(self) -> None:
        """A security score >= 9.0 blocks even below the high band."""
        exit_code, _, _, _ = self.run_gate(
            gate_env(), [[make_analysis(5)], [make_alert("py/rule", "medium", "9.8")]]
        )
        self.assertEqual(1, exit_code)

    def test_clean_analysis_passes(self) -> None:
        """Medium/low alerts without a blocking score exit 0."""
        alerts = [make_alert("py/rule", "medium", "5.5"), make_alert("py/other", "low", None)]
        exit_code, stdout, _, _ = self.run_gate(gate_env(), [[make_analysis(5)], alerts])
        self.assertEqual(0, exit_code)
        self.assertIn("none high/critical", stdout)

    def test_no_open_alerts_passes(self) -> None:
        """An analysis without open alerts exits 0."""
        exit_code, _, _, _ = self.run_gate(gate_env(), [[make_analysis(5)], []])
        self.assertEqual(0, exit_code)

    def test_non_numeric_score_does_not_block(self) -> None:
        """An unparseable score is not treated as blocking."""
        exit_code, _, _, _ = self.run_gate(
            gate_env(), [[make_analysis(5)], [make_alert("py/rule", "note", "n/a")]]
        )
        self.assertEqual(0, exit_code)


class FindCurrentAnalysisTests(unittest.TestCase):
    """Unit tests for the analysis selection helper."""

    def test_picks_newest_matching_analysis(self) -> None:
        """The newest analysis of the current merge commit wins."""
        analyses = [make_analysis(1), make_analysis(2), make_analysis(3, commit_sha="3" * 40)]
        found = check_codeql_alerts.find_current_analysis(analyses, MERGE_SHA)
        if found is None:
            self.fail("Expected an analysis for the current merge commit")
        self.assertEqual(2, found["id"])

    def test_ignores_other_categories(self) -> None:
        """Analyses without a /language: category are ignored."""
        analysis = make_analysis(1)
        analysis["category"] = "/other"
        self.assertIsNone(check_codeql_alerts.find_current_analysis([analysis], MERGE_SHA))


if __name__ == "__main__":
    unittest.main()
