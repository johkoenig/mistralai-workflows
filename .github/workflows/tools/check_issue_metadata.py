# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Validate native issue types and labels from GitHub issue and pull request events."""

import json
import os
import sys

NATIVE_TYPES = frozenset({"Bug", "Feature", "Task"})
TYPE_LABELS = frozenset({"bug", "enhancement", "documentation", "question"})
# Pull requests additionally accept the label automated dependency updates carry.
PR_TYPE_LABELS = TYPE_LABELS | {"dependencies"}


def validate_labels(item: dict[str, object], allowed: frozenset[str] = TYPE_LABELS) -> list[str]:
    """Return label errors for an issue or pull request payload against the allowed type labels.

    Args:
        item (dict[str, object]): The issue or pull request object of the GitHub event payload.
        allowed (frozenset[str]): Type labels that satisfy the requirement. Defaults to TYPE_LABELS.

    Returns:
        list[str]: One error when no allowed type label is present, else empty.
    """
    label_names = set()
    labels = item.get("labels")
    if isinstance(labels, list):
        for label in labels:
            if isinstance(label, dict):
                name = label.get("name")
                if isinstance(name, str):
                    label_names.add(name)
    if not label_names.intersection(allowed):
        return [f"at least one type label is required: {', '.join(sorted(allowed))}"]
    return []


def validate_issue(issue: dict[str, object]) -> list[str]:
    """Return metadata errors without inferring labels from the native type.

    Args:
        issue (dict[str, object]): The `issue` object of the GitHub event payload.

    Returns:
        list[str]: Errors for a missing or unknown native type and for a missing type label.
    """
    errors = []
    issue_type = issue.get("type")
    type_name = issue_type.get("name") if isinstance(issue_type, dict) else None
    if type_name not in NATIVE_TYPES:
        errors.append("native issue type must be one of: Bug, Feature, Task")
    errors.extend(validate_labels(issue))
    return errors


def main() -> int:
    """Validate the issue or pull request contained in the event payload.

    Returns:
        int: 0 when the metadata is valid, 1 on validation errors, 2 when the event cannot be read or has no subject.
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

    issue = event.get("issue") if isinstance(event, dict) else None
    pull_request = event.get("pull_request") if isinstance(event, dict) else None
    if isinstance(issue, dict):
        subject = "Issue"
        errors = validate_issue(issue)
    elif isinstance(pull_request, dict):
        subject = "Pull request"
        errors = validate_labels(pull_request, PR_TYPE_LABELS)
    else:
        print("Metadata event payload contains neither an issue nor a pull request")
        return 2
    for error in errors:
        print(f"{subject} metadata error: {error}")
    if errors:
        return 1
    print(f"{subject} metadata check passed (EG-DEV-31).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
