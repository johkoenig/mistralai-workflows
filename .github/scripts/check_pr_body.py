# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Validate that a pull request body references its governing issue."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

ISSUE_REFERENCE = re.compile(
    r"(?i)\b(?:close[sd]?|fix(?:es)?|resolve[sd]?|refs?|related\s+to|part\s+of)"
    r"\s+\[?#\d+\]?(?![\dA-Za-z])"
)
TRIVIAL_EXCEPTION = re.compile(r"(?im)^[ \t]*trivial fix exception:[ \t]*(\S.*)$")
TRIVIAL_REASON = re.compile(r"(?i)\b(?:typo|link)\b")
IGNORED_CONTENT = (
    re.compile(r"<!--.*?-->", re.DOTALL),
    re.compile(r"```.*?```", re.DOTALL),
)


def _visible_body(body: str) -> str:
    """Remove template comments and fenced examples from a pull request body.

    Args:
        body: Raw pull request body.

    Returns:
        Body text that can satisfy the issue-reference check.
    """
    for pattern in IGNORED_CONTENT:
        body = pattern.sub("", body)
    return body


def validate_body(body: str) -> list[str]:
    """Return issue-reference violations without reproducing body content.

    Args:
        body: Raw pull request body.

    Returns:
        Human-readable violations; empty when the body satisfies EG-GIT-16.
    """
    visible = _visible_body(body)
    if ISSUE_REFERENCE.search(visible):
        return []
    exception = TRIVIAL_EXCEPTION.search(visible)
    if exception is None:
        return [
            (
                "reference a governing issue with Refs, Closes, Fixes, or Resolves "
                "and an issue number"
            )
        ]
    if not TRIVIAL_REASON.search(exception.group(1)):
        return ["trivial fix exception must state a typo or link repair reason"]
    return []


def main() -> int:
    """Validate the current event's pull request body."""
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    if event_name == "push":
        print("Pull request body check not applicable for push events.")
        return 0
    if event_name != "pull_request":
        print("GITHUB_EVENT_NAME must identify a pull_request or push event.")
        return 2
    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    if not event_path:
        print("GITHUB_EVENT_PATH is missing.")
        return 2
    try:
        event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(f"Could not read the event payload ({type(error).__name__}).")
        return 2
    if not isinstance(event, dict) or not isinstance(event.get("pull_request"), dict):
        print("Pull request event payload is invalid.")
        return 2
    body = event["pull_request"].get("body")
    errors = validate_body(body if isinstance(body, str) else "")
    for error in errors:
        print(f"Pull request body check failed: {error}")
    if errors:
        return 1
    print("Pull request body check passed (EG-GIT-16).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
