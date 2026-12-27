# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Wait for area-specific productive pipeline gates and verify all are green.

The productive pipeline is split into area-specific workflows
(``ci-pdf.yml``, ``ci-odf.yml``, ``ci-email.yml``, ``ci-http.yml``,
``ci-util.yml``, ``ci-worker.yml``, ``ci-packages.yml``,
``ci-deployment.yml``), each carrying its own aggregate gate job. This script
implements the ``ci-gate`` aggregate in ``ci.yml``: because GitHub Actions
``needs:`` cannot cross workflow files, ``ci-gate`` polls the check-runs API
for the area aggregate check runs on the target SHA and fails when any
required area gate is missing or not green. The required check context
``ci-gate`` (the job ``name:``) is unchanged, so the main ruleset needs no
update.

Environment:
    TARGET_SHA          Required. Commit SHA to check (PR head or push SHA).
    GITHUB_REPOSITORY   Required. ``owner/repo`` slug.
    GH_TOKEN            Required. GitHub token with ``actions: read``.

Exit codes: 0 when all area gates are green, 1 on missing or non-green
gates (any conclusion other than ``success`` — including ``skipped``), 2 on
usage or API errors.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from typing import Any

# Area aggregate gate job names (the `name:` field of each area workflow's
# aggregate job). These are the check-run names the API returns. Every
# productive check from the pre-split ci.yml lives in exactly one area
# workflow, and each area workflow aggregates its jobs into one gate here.
# The gate list has exactly one authoritative source: this set.
EXPECTED_GATES = frozenset(
    {
        "pdf-gate",
        "odf-gate",
        "email-gate",
        "http-gate",
        "util-gate",
        "worker-gate",
        "packages-gate",
        "deployment-gate",
    }
)

# Fail-closed conclusion classification (issue #333, AG-03): `success` is the
# only green conclusion. Every other concluded state — `failure`, `cancelled`,
# `skipped`, `timed_out`, `neutral`, `action_required` — fails the gate
# immediately, so a skipped area gate can never leave the aggregate green. A
# gate without a conclusion yet (`queued`/`in_progress`) maps to `pending`
# and keeps polling; a gate absent from the check-runs response is missing
# and fails at the poll timeout.
GREEN_CONCLUSION = "success"
PENDING_RESULT = "pending"

# Poll cadence and timeout: the slowest area job is the docker build/scan
# stage (30-minute job timeout), so the gate waits up to 40 minutes for all
# area aggregates to report. API calls time out after 30 s.
POLL_SECONDS = 15
TIMEOUT_SECONDS = 2400
API_TIMEOUT_SECONDS = 30


class GateError(Exception):
    """A fail-closed gate violation; printed with exit code 1 or 2."""


def _gh_api(endpoint: str) -> dict[str, Any]:
    """Run `gh api` and return parsed JSON; raise GateError on any failure.

    Args:
        endpoint (str): API endpoint passed after `gh api`.

    Returns:
        dict[str, Any]: Parsed JSON response body.

    Raises:
        GateError: When gh is missing, GH_TOKEN is unset, the call times out,
            or the API returns a non-zero exit code.
    """
    if not os.environ.get("GH_TOKEN"):
        raise GateError("GH_TOKEN is required in the environment")
    try:
        result = subprocess.run(
            ["gh", "api", endpoint],
            capture_output=True,
            text=True,
            timeout=API_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise GateError(f"gh api failed to execute: {error}") from error
    if result.returncode != 0:
        raise GateError(f"gh api {endpoint} failed: {result.stderr.strip()}")
    return json.loads(result.stdout)  # type: ignore[no-any-return]


def _latest_gate_statuses(sha: str, repo: str) -> dict[str, str]:
    """Fetch the latest conclusion per expected gate name for the given SHA.

    Args:
        sha (str): Commit SHA to query.
        repo (str): ``owner/repo`` slug.

    Returns:
        dict[str, str]: Gate name to its latest conclusion. A check run that
            exists but has no conclusion yet (``queued``/``in_progress``)
            maps to ``"pending"``. When several runs share one gate name, the
            newest by ``started_at``/``created_at`` wins.
    """
    endpoint = f"repos/{repo}/commits/{sha}/check-runs?per_page=100"
    data = _gh_api(endpoint)
    # Track the newest run per gate name by timestamp so re-runs supersede
    # stale conclusions.
    newest: dict[str, tuple[str, str]] = {}
    for run in data.get("check_runs", []):
        name = run.get("name", "")
        if name not in EXPECTED_GATES:
            continue
        timestamp = run.get("started_at") or run.get("created_at") or ""
        conclusion = run.get("conclusion")
        status = run.get("status", "")
        if conclusion:
            value = conclusion
        elif status in ("queued", "in_progress", "pending"):
            value = PENDING_RESULT
        else:
            continue
        previous = newest.get(name)
        if previous is None or timestamp >= previous[0]:
            newest[name] = (timestamp, value)
    return {name: value for name, (_, value) in newest.items()}


def main() -> int:
    """Poll the check-runs API until all area gates are green or time out.

    Returns:
        int: Exit code 0 (all green), 1 (missing or non-green gates,
            including skipped), 2 (usage or API error).
    """
    target_sha = os.environ.get("TARGET_SHA")
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not target_sha or not repo:
        print(
            "Usage: TARGET_SHA=<sha> GITHUB_REPOSITORY=<owner/repo> "
            "GH_TOKEN=<token> check_ci_gate.py"
        )
        return 2

    deadline = time.time() + TIMEOUT_SECONDS
    while True:
        try:
            statuses = _latest_gate_statuses(target_sha, repo)
        except GateError as error:
            print(f"ERROR: {error}")
            return 2

        missing = EXPECTED_GATES - set(statuses)
        pending = sorted(k for k, v in statuses.items() if v == PENDING_RESULT)
        failed = sorted(
            f"{k}={v}"
            for k, v in statuses.items()
            if v not in (GREEN_CONCLUSION, PENDING_RESULT)
        )

        if not missing and not pending and not failed:
            print("All area gates green before merge")
            return 0

        if failed:
            print("Not all area gates green before merge: " + ", ".join(failed))
            return 1

        if time.time() >= deadline:
            parts: list[str] = []
            if missing:
                parts.append("missing: " + ", ".join(sorted(missing)))
            if pending:
                parts.append("pending: " + ", ".join(pending))
            print("Timed out waiting for area gates — " + "; ".join(parts))
            return 1

        print(f"Waiting for area gates... missing={sorted(missing)} pending={pending}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
