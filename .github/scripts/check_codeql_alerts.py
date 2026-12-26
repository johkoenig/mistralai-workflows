# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Fail the required CI check when CodeQL reports open high/critical alerts on the PR head.

The CodeQL workflow (`.github/workflows/codeql.yml`) uploads analysis results to the
repository's Security tab. The main ruleset cannot be edited through the API from an agent
session, so this step enforces the alert policy inside the existing required CI check: it
queries the newest code-scanning analysis for the PR head SHA and exits non-zero if it has
open alerts with severity critical or high (or a security_severity_score >= 9.0).

When no analysis exists yet for the head (e.g. fork PRs, or the CodeQL run has not finished),
the step passes with a note - in that case the "Analyze (python)" check from codeql.yml is
the authoritative gate once the owner adds it to the required status checks of the main
ruleset (Settings > Rules). Uses only the runner's stock python3 and urllib.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from typing import Any, cast

BLOCKING_SEVERITIES = {"critical", "high"}
BLOCKING_SCORE = 9.0  # CVSS >= 9.0 counts as critical even if severity is lower


def api_get(url: str, token: str) -> dict[str, Any] | list[Any]:
    """One authenticated GET against the GitHub API.

    Args:
        url (str): The GitHub API URL.
        token (str): The authentication token.

    Returns:
        dict[str, Any] | list[Any]: The parsed JSON response.
    """
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(request) as response:
        return cast(dict[str, Any] | list[Any], json.load(response))


def main() -> int:
    """Exit 1 when the newest analysis of the head SHA has blocking open alerts.

    Returns:
        int: Exit code 0 or 1.
    """
    sha = sys.argv[1] if len(sys.argv) > 1 else ""
    repository = os.environ.get("REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN", "")
    if not sha or not repository or not token:
        print("no head SHA / REPOSITORY / GITHUB_TOKEN - skipping alert gate")
        return 0
    analyses = cast(
        list[dict[str, Any]],
        api_get(
            f"https://api.github.com/repos/{repository}/code-scanning/analyses"
            f"?ref={sha}&per_page=100",
            token,
        ),
    )
    completed = [
        a
        for a in analyses
        if a.get("analysis_status") == "complete"
        and a.get("category", "").startswith("/language:")
    ]
    if not completed:
        print(
            f"no completed CodeQL analysis for {sha} yet - alert gate passes; "
            "the codeql.yml check is authoritative"
        )
        return 0
    latest = max(completed, key=lambda a: a.get("id", 0))
    alerts = cast(
        list[dict[str, Any]],
        api_get(
            f"https://api.github.com/repos/{repository}/code-scanning/analyses/{latest['id']}"
            "/alerts?state=open&per_page=100",
            token,
        ),
    )
    blocking = [
        a
        for a in alerts
        if a.get("rule", {}).get("severity") in BLOCKING_SEVERITIES
        or float(a.get("rule", {}).get("security_severity") or 0.0) >= BLOCKING_SCORE
    ]
    if not blocking:
        print(
            f"CodeQL analysis {latest['id']} for {sha[:8]}: {len(alerts)} open alert(s), none high/critical - OK"
        )
        return 0
    print(
        f"CodeQL analysis {latest['id']} for {sha[:8]} has {len(blocking)} blocking open alert(s):"
    )
    for alert in blocking:
        rule = alert.get("rule", {})
        print(
            f"  - {rule.get('id', '?')} severity={rule.get('severity')} "
            f"score={rule.get('security_severity')} at "
            f"{alert.get('most_recent_instance', {}).get('location', {}).get('path', '?')}"
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())
