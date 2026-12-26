# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Evaluate root workflow aggregate gates event-aware (EG-DEV-50, #185).

The aggregate jobs of the root workflows (``eg.yml`` and ``eg-pr-metadata.yml``)
are the pinned required checks. Their evaluation fails closed: on
``pull_request`` events every needed job must report ``success``; an unexpectedly
``skipped`` required job must not leave the aggregate green. On ``push`` events
(``eg.yml`` only) ``skipped`` is tolerated exclusively for the explicitly
allowlisted pull-request-only job IDs — jobs guarded by
``if: github.event_name == 'pull_request'`` legitimately report ``skipped``
there. ``eg-pr-metadata.yml`` has no push trigger and no pull-request-only jobs,
so only ``success`` passes there. Any other event name is a configuration
error and fails closed.

The module is standard-library only and shared by both aggregates. Configuration
comes from environment variables:

Environment:
    NEEDS_JSON         Required. JSON object of the ``needs`` context as produced
                       by ``${{ toJSON(needs) }}``: job ID to an object with a
                       ``result`` field.
    EVENT_NAME         Required. GitHub event name (``github.event_name``).
    PR_ONLY_JOB_IDS    Optional. Comma-separated job IDs that are pull-request-only
                       and may report ``skipped`` on ``push`` events. Defaults to
                       an empty allowlist.

Exit codes: 0 when all needed jobs are green, 1 on gate violations, 2 on usage
or configuration errors (missing variables, malformed needs context, unknown
event name).

Usage (GitHub Actions):
    NEEDS_JSON='...' EVENT_NAME=pull_request PR_ONLY_JOB_IDS="a,b" \
        python3 .github/workflows/tools/check_aggregate_gate.py
"""

import json
import os
import sys
from typing import Any

EVENT_PULL_REQUEST = "pull_request"
EVENT_PUSH = "push"
RESULT_SUCCESS = "success"
RESULT_SKIPPED = "skipped"


def parse_allowlist(raw: str | None) -> frozenset[str]:
    """Parse the comma-separated allowlist of pull-request-only job IDs.

    Args:
        raw (str | None): Raw PR_ONLY_JOB_IDS value, None when unset.

    Returns:
        frozenset[str]: Job IDs allowed to report ``skipped`` on push events,
            empty when the variable is unset or blank.
    """
    if raw is None:
        return frozenset()
    return frozenset(job_id.strip() for job_id in raw.split(",") if job_id.strip())


def load_needs(raw: str) -> dict[str, Any]:
    """Parse and validate the needs context from the NEEDS_JSON variable.

    Args:
        raw (str): JSON object of the needs context as produced by toJSON(needs).

    Returns:
        dict[str, Any]: Needs context mapping job IDs to their result objects.

    Raises:
        RuntimeError: When the value is not valid JSON, not a JSON object, or an
            entry lacks a string ``result`` field. Callers fail closed.
    """
    try:
        needs = json.loads(raw)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"NEEDS_JSON is not valid JSON: {type(error).__name__}") from error
    if not isinstance(needs, dict):
        raise RuntimeError("NEEDS_JSON is not a JSON object")
    for job_id, entry in needs.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("result"), str):
            raise RuntimeError(f"NEEDS_JSON entry {job_id!r} has no string 'result' field")
    return needs


def evaluate_gate(needs: dict[str, Any], event_name: str, pull_request_only_jobs: frozenset[str]) -> list[str]:
    """Evaluate one aggregate needs context for the given event.

    On ``pull_request`` every needed job must report ``success``. On ``push``
    ``skipped`` is accepted only for job IDs in ``pull_request_only_jobs``;
    every other non-success result is a violation on both events. Any other
    event name is a configuration error.

    Args:
        needs (dict[str, Any]): Needs context mapping job IDs to result objects.
        event_name (str): GitHub event name (``github.event_name``).
        pull_request_only_jobs (frozenset[str]): Job IDs allowed to be skipped on push.

    Returns:
        list[str]: One message per violation; empty when all gates are green.

    Raises:
        RuntimeError: When the event name is not ``pull_request`` or ``push``.
    """
    if event_name not in (EVENT_PULL_REQUEST, EVENT_PUSH):
        raise RuntimeError(f"Unsupported event name for aggregate gate: {event_name!r}")
    violations = []
    for job_id, entry in needs.items():
        result = entry["result"]
        if result == RESULT_SUCCESS:
            continue
        if event_name == EVENT_PUSH and result == RESULT_SKIPPED and job_id in pull_request_only_jobs:
            continue
        violations.append(f"{job_id}={result}")
    return violations


def main() -> int:
    """Evaluate the aggregate gate from the environment and report the result.

    Returns:
        int: 0 when all needed jobs are green, 1 on gate violations, 2 on usage
            or configuration errors.
    """
    event_name = os.environ.get("EVENT_NAME")
    needs_raw = os.environ.get("NEEDS_JSON")
    if not event_name or needs_raw is None:
        print("Usage: EVENT_NAME=<event> NEEDS_JSON=<needs-json> [PR_ONLY_JOB_IDS=\"a,b\"] check_aggregate_gate.py")
        return 2
    try:
        needs = load_needs(needs_raw)
        violations = evaluate_gate(needs, event_name, parse_allowlist(os.environ.get("PR_ONLY_JOB_IDS")))
    except RuntimeError as error:
        print(f"ERROR: {error}")
        return 2
    if violations:
        print("Not all checks green before merge: " + ", ".join(violations))
        return 1
    print(f"All checks green before merge ({event_name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
