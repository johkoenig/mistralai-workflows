# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Fail the CI gate when CodeQL reports open high/critical alerts on the PR head.

The CodeQL workflow (`.github/workflows/codeql.yml`) analyzes the pull-request
test-merge commit (`refs/pull/<n>/merge`, the event payload's `merge_commit_sha`,
which is also what `actions/checkout` checks out on `pull_request` events) and
uploads the analysis to the repository's Security tab. The alert-gate step in
`.github/workflows/eg-pipeline.yml` (`static-security`, step "CodeQL alerts on the PR
head") wires the inputs this script needs: `REPOSITORY` (from
`github.repository`), `GITHUB_TOKEN`, `PR_NUMBER`, `MERGE_SHA` (the event's
`merge_commit_sha`) and `HEAD_REPOSITORY` (the head repo's full name) as
environment variables, plus the head SHA as `argv[1]`.

Gate semantics (fail closed):

- Missing input (head SHA, `REPOSITORY`, `GITHUB_TOKEN`, or the pull-request
  context variables) exits 2 instead of skipping.
- Same-repository pull requests: the script polls the code-scanning analyses
  of `refs/pull/<n>/merge` until the completed CodeQL analysis of the current
  merge commit exists (wait budget `CODEQL_GATE_TIMEOUT_SECONDS`, default 600,
  polled every `CODEQL_GATE_POLL_SECONDS`, default 15) and exits 1 when the
  budget expires without an analysis. The wait absorbs the race with
  `codeql.yml`, which starts on the same event. The analysis is matched by its
  `commit_sha` because GitHub keys pull-request analyses by the merge ref and
  the merge-commit SHA, not by the head SHA.
- Fork pull requests (`HEAD_REPOSITORY` != `REPOSITORY`): CodeQL cannot upload
  code-scanning analyses from fork pull requests because `security-events:
  write` is not granted to fork tokens, so no analysis can ever exist for the
  head. The gate passes with an explicit note (exit 0); fork PRs remain covered
  by the semgrep and gitleaks gates in the same job, and the owner can
  additionally require the `Analyze (python)` check in the main ruleset.
- Blocking alerts: open alerts on the merge ref with severity `critical` or
  `high` (or a `security_severity` score >= 9.0) exit 1; a clean analysis exits
  0. Alerts inherited from the base branch count too, because the merge commit
  contains it; dismissed alerts are excluded by the `state=open` filter.

Only the runner's stock python3 and urllib are used.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any, cast

BLOCKING_SEVERITIES = {"critical", "high"}
BLOCKING_SCORE = 9.0  # CVSS >= 9.0 counts as critical even below the high band
DEFAULT_TIMEOUT_SECONDS = 600  # analysis wait budget; the job timeout is 20 min
DEFAULT_POLL_SECONDS = 15  # pause between two analysis-list polls


def api_get(url: str, token: str) -> dict[str, Any] | list[Any]:
    """One authenticated GET against the GitHub API.

    Args:
        url (str): The GitHub API URL.
        token (str): The authentication token.

    Returns:
        dict[str, Any] | list[Any]: The parsed JSON response.

    Raises:
        RuntimeError: When the request fails (fail closed upstream).
    """
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(request) as response:
            return cast(dict[str, Any] | list[Any], json.load(response))
    except urllib.error.URLError as error:
        raise RuntimeError(f"GitHub API request failed for {url}: {error}") from error


def find_current_analysis(
    analyses: list[dict[str, Any]], merge_sha: str
) -> dict[str, Any] | None:
    """Return the newest completed CodeQL analysis of the merge commit, or None.

    Args:
        analyses (list[dict[str, Any]]): Code-scanning analyses of the PR merge ref.
        merge_sha (str): The current test-merge commit SHA to match.

    Returns:
        dict[str, Any] | None: The newest matching analysis, or None when absent.
    """
    candidates = [
        analysis
        for analysis in analyses
        if analysis.get("category", "").startswith("/language:")
        and not analysis.get("error")
        and analysis.get("commit_sha") == merge_sha
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda analysis: analysis.get("id", 0))


def is_blocking(alert: dict[str, Any]) -> bool:
    """Return True when an open alert is high/critical or scores >= 9.0.

    Args:
        alert (dict[str, Any]): One code-scanning alert.

    Returns:
        bool: True when the alert blocks the gate.
    """
    rule = alert.get("rule") or {}
    if rule.get("severity") in BLOCKING_SEVERITIES:
        return True
    score = rule.get("security_severity")
    if score is None:
        return False
    try:
        return float(score) >= BLOCKING_SCORE
    except (TypeError, ValueError):
        return False


def wait_for_analysis(
    repository: str,
    token: str,
    pr_number: str,
    merge_sha: str,
    timeout_seconds: int,
    poll_seconds: int,
) -> dict[str, Any] | None:
    """Poll the analyses list until the merge commit has a completed analysis.

    Args:
        repository (str): The repository full name (owner/repo).
        token (str): The authentication token.
        pr_number (str): The pull-request number.
        merge_sha (str): The current test-merge commit SHA to wait for.
        timeout_seconds (int): Overall wait budget in seconds.
        poll_seconds (int): Pause between two polls in seconds.

    Returns:
        dict[str, Any] | None: The completed analysis, or None on timeout.
    """
    deadline = time.monotonic() + timeout_seconds
    while True:
        analyses = cast(
            list[dict[str, Any]],
            api_get(
                f"https://api.github.com/repos/{repository}/code-scanning/analyses"
                f"?ref=refs/pull/{pr_number}/merge&per_page=100",
                token,
            ),
        )
        analysis = find_current_analysis(analyses, merge_sha)
        if analysis is not None:
            return analysis
        if time.monotonic() >= deadline:
            return None
        time.sleep(poll_seconds)


def read_seconds_env(name: str, default: int) -> int | None:
    """Read a seconds-valued environment variable, or None when it is invalid.

    Args:
        name (str): The environment variable name.
        default (int): The default when the variable is unset or empty.

    Returns:
        int | None: The parsed seconds, or None when the value is invalid.
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return None
    if value < 0:
        return None
    return value


def main() -> int:
    """Run the alert gate and return the process exit code.

    Returns:
        int: 0 when the gate passes, 1 on blocking alerts, a missing analysis
            or an API failure, 2 on missing or invalid input.
    """
    sha = sys.argv[1] if len(sys.argv) > 1 else ""
    repository = os.environ.get("REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN", "")
    if not sha or not repository or not token:
        print(
            "missing head SHA / REPOSITORY / GITHUB_TOKEN - failing closed",
            file=sys.stderr,
        )
        return 2
    if os.environ.get("GITHUB_EVENT_NAME", "") != "pull_request":
        print("GITHUB_EVENT_NAME is not pull_request - failing closed", file=sys.stderr)
        return 2
    pr_number = os.environ.get("PR_NUMBER", "")
    merge_sha = os.environ.get("MERGE_SHA", "")
    head_repository = os.environ.get("HEAD_REPOSITORY", "")
    if not pr_number or not merge_sha or not head_repository:
        print(
            "missing PR_NUMBER / MERGE_SHA / HEAD_REPOSITORY - failing closed",
            file=sys.stderr,
        )
        return 2
    if head_repository != repository:
        print(
            f"fork pull request (head repository {head_repository} != {repository}): CodeQL cannot"
            " upload code-scanning analyses from fork pull requests (security-events: write is not"
            " granted to fork tokens), so no analysis exists for the head - passing with a note;"
            " semgrep and gitleaks still gate this run"
        )
        return 0
    timeout_seconds = read_seconds_env(
        "CODEQL_GATE_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS
    )
    poll_seconds = read_seconds_env("CODEQL_GATE_POLL_SECONDS", DEFAULT_POLL_SECONDS)
    if timeout_seconds is None or poll_seconds is None:
        print(
            "invalid CODEQL_GATE_TIMEOUT_SECONDS / CODEQL_GATE_POLL_SECONDS - failing closed",
            file=sys.stderr,
        )
        return 2
    try:
        analysis = wait_for_analysis(
            repository, token, pr_number, merge_sha, timeout_seconds, poll_seconds
        )
    except RuntimeError as error:
        print(f"analyses query failed: {error} - failing closed", file=sys.stderr)
        return 1
    if analysis is None:
        print(
            f"no completed CodeQL analysis for merge commit {merge_sha[:8]} of PR #{pr_number}"
            f" within {timeout_seconds}s - failing closed",
            file=sys.stderr,
        )
        return 1
    try:
        alerts = cast(
            list[dict[str, Any]],
            api_get(
                f"https://api.github.com/repos/{repository}/code-scanning/alerts"
                f"?state=open&ref=refs/pull/{pr_number}/merge&tool_name=CodeQL&per_page=100",
                token,
            ),
        )
    except RuntimeError as error:
        print(f"alerts query failed: {error} - failing closed", file=sys.stderr)
        return 1
    blocking = [alert for alert in alerts if is_blocking(alert)]
    if not blocking:
        print(
            f"CodeQL analysis {analysis.get('id')} for PR #{pr_number} (head {sha[:8]}):"
            f" {len(alerts)} open alert(s), none high/critical - OK"
        )
        return 0
    print(
        f"CodeQL analysis {analysis.get('id')} for PR #{pr_number} (head {sha[:8]}) has"
        f" {len(blocking)} blocking open alert(s):"
    )
    for alert in blocking:
        rule = alert.get("rule") or {}
        print(
            f"  - {rule.get('id', '?')} severity={rule.get('severity')}"
            f" score={rule.get('security_severity')} at"
            f" {alert.get('most_recent_instance', {}).get('location', {}).get('path', '?')}"
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())
