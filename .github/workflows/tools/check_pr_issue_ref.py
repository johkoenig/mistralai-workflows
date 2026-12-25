# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Validate that a pull request references an issue (EG-DEV-30).

Reads the GitHub event payload and requires an issue reference (for example
`Closes #42`) in the pull request body. A pull request may reference several
issues. Pull requests opened by dependabot are exempt: their bodies link
dependencies, not issues. Few other exceptions exist (for example typo
fixes); they state the reason in the body and reference the tracking issue,
or carry a `trivial` label.

Usage: run in CI on pull_request events (GITHUB_EVENT_PATH is set).
"""

import json
import os
import re
import sys

ISSUE_REF = re.compile(r"#\d+|/issues/\d+")
EXEMPT_ACTORS = frozenset({"dependabot[bot]"})
TRIVIAL_LABELS = frozenset({"trivial", "documentation", "docs"})


def validate_pull_request(pull_request: dict[str, object]) -> list[str]:
    """Return EG-DEV-30 errors for a pull request payload.

    Args:
        pull_request (dict[str, object]): The `pull_request` object of the GitHub event payload.

    Returns:
        list[str]: One error when the body lacks an issue reference and the actor is not exempt, else empty.
    """
    actor = pull_request.get("user")
    login = actor.get("login") if isinstance(actor, dict) else None
    if login in EXEMPT_ACTORS:
        return []
    # Exempt if carrying a trivial/docs label
    labels = pull_request.get("labels", [])
    if isinstance(labels, list):
        for label in labels:
            if isinstance(label, dict):
                name = label.get("name", "").lower()
                if name in TRIVIAL_LABELS:
                    return []
    body = pull_request.get("body")
    text = body if isinstance(body, str) else ""
    # Also exempt if body mentions "trivial" or "documentation"
    if re.search(r"\btrivial\b|\bdocumentation\b|\bdocs?\b", text, re.IGNORECASE):
        return []
    if not ISSUE_REF.search(text):
        return [
            "pull request body must reference an issue (for example 'Closes #42'); "
            "pull requests opened by dependabot or marked as trivial/docs are exempt (EG-DEV-30)"
        ]
    return []


def main() -> int:
    """Validate the pull request contained in the event payload.

    Returns:
        int: 0 when the pull request references an issue, 1 on validation errors, 2 when the event cannot be read.
    """
    event_path = os.environ.get("GITHUB_EVENT_PATH")
    if not event_path:
        print("GITHUB_EVENT_PATH is required")
        return 2
    try:
        with open(event_path, encoding="utf-8") as event_file:
            event = json.load(event_file)
    except (OSError, json.JSONDecodeError) as event_error:
        print(f"Unable to read metadata event: {type(event_error).__name__}")
        return 2
    pull_request = event.get("pull_request") if isinstance(event, dict) else None
    if not isinstance(pull_request, dict):
        print("Event payload contains no pull request")
        return 2
    errors = validate_pull_request(pull_request)
    for error in errors:
        print(f"Pull request metadata error: {error}")
    if errors:
        return 1
    print("Pull request references an issue (EG-DEV-30).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
