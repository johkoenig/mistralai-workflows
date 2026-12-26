# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Validate that a pull request references an issue (EG-DEV-30).

Reads the GitHub event payload and requires an issue reference (for example
`Closes #42`) in the pull request body. A pull request may reference several
issues. Issue traceability is the default; exemptions come only from explicit
metadata, never from body keywords:

- Pull requests opened by dependabot are exempt: their bodies link
  dependencies, not issues.
- Pull requests carrying one of the exempt labels `small-fix`, `release`, or
  `documentation` (case-insensitive) are exempt. The labels are declarations
  for the gate; the reviewer checks that `small-fix` and `release` are
  used within their documented scope (EG-DEV-30) and corrects misuse by adding
  an issue reference or removing the label.

`opened` and `unlabeled` events are settled for ITEM_SETTLE_DELAY_SECONDS and
re-fetched through the GitHub API before validation (see item_event.py), so
metadata added right after the event wins over the event snapshot. All other
actions validate the event snapshot without sleeping. API and configuration
failures fail closed.

Usage: run in CI on pull_request events (GITHUB_EVENT_PATH is set).
"""

import os
import re
import sys

import item_event

ISSUE_REF = re.compile(r"#\d+|/issues/\d+")
EXEMPT_ACTORS = frozenset({"dependabot[bot]"})
EXEMPT_LABELS = frozenset({"small-fix", "release", "documentation"})


def validate_pull_request(pull_request: dict[str, object]) -> list[str]:
    """Return EG-DEV-30 errors for a pull request payload.

    Args:
        pull_request (dict[str, object]): The `pull_request` object of the GitHub event payload.

    Returns:
        list[str]: One error when the body lacks an issue reference and neither the actor nor a label exempts, else empty.
    """
    actor = pull_request.get("user")
    login = actor.get("login") if isinstance(actor, dict) else None
    if login in EXEMPT_ACTORS:
        return []
    labels = pull_request.get("labels", [])
    if isinstance(labels, list):
        for label in labels:
            if isinstance(label, dict):
                name = label.get("name", "").lower()
                if name in EXEMPT_LABELS:
                    return []
    body = pull_request.get("body")
    text = body if isinstance(body, str) else ""
    if not ISSUE_REF.search(text):
        return [
            "pull request body must reference an issue (for example 'Closes #42'); "
            "pull requests opened by dependabot or carrying the label small-fix, release, or documentation are exempt (EG-DEV-30)"
        ]
    return []


def main() -> int:
    """Validate the pull request contained in the event payload.

    Returns:
        int: 0 when the pull request references an issue, 1 on validation errors,
            2 when the event cannot be read or settled (fail closed).
    """
    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    if not event_path:
        print("GITHUB_EVENT_PATH is required")
        return 2
    try:
        event = item_event.load_event(event_path)
        pull_request = item_event.current_pull_request(
            event,
            os.environ.get("GITHUB_TOKEN", ""),
            os.environ.get("GITHUB_REPOSITORY", ""),
            os.environ.get("ITEM_SETTLE_DELAY_SECONDS"),
        )
    except RuntimeError as error:
        print(f"Unable to read or settle pull request event: {error}")
        return 2
    errors = validate_pull_request(pull_request)
    for message in errors:
        print(f"Pull request metadata error: {message}")
    if errors:
        return 1
    print("Pull request references an issue (EG-DEV-30).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
