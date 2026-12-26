# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Validate item metadata from GitHub issue and pull request events (EG-DEV-31).

An item is either an issue or a pull request. Issues carry a native type
(Bug, Feature, or Task — GitHub-defined and not customizable) and at least one
label other than `needs-triage`. Pull requests have no native type and carry at
least one label other than `needs-triage`. Labels are arbitrary and
repo-defined: every label counts except `needs-triage`, which itself marks an
item as untriaged. Labels are never inferred from the native type.

Pull request `opened` and `unlabeled` events are settled for
ITEM_SETTLE_DELAY_SECONDS and re-fetched through the GitHub API before
validation (see item_event.py); all other actions validate the event snapshot
without sleeping. API and configuration failures fail closed.

Usage (GitHub Actions, issue and pull_request events):
    python3 .github/workflows/tools/check_item_metadata.py
"""

import os
import sys
from typing import Any

import item_event

NATIVE_TYPES = frozenset({"Bug", "Feature", "Task"})
TRIAGE_LABEL = "needs-triage"


def label_names(item: dict[str, Any]) -> set[str]:
    """Return the label names of an issue or pull request payload.

    Args:
        item (dict[str, Any]): GitHub issue or pull request payload.

    Returns:
        set[str]: Names of the labels attached to the item, empty when the
            payload carries no label list.
    """
    names: set[str] = set()
    labels = item.get("labels")
    if isinstance(labels, list):
        for entry in labels:
            if isinstance(entry, dict):
                name = entry.get("name")
                if isinstance(name, str):
                    names.add(name)
    return names


def validate_labels(item: dict[str, Any]) -> list[str]:
    """Check that at least one label other than `needs-triage` is attached.

    Args:
        item (dict[str, Any]): GitHub issue or pull request payload.

    Returns:
        list[str]: One error when no such label is present, else empty.
    """
    if not label_names(item) - {TRIAGE_LABEL}:
        return [f"at least one label other than '{TRIAGE_LABEL}' is required (EG-DEV-31)"]
    return []


def validate_issue(issue: dict[str, Any]) -> list[str]:
    """Check native type and labels of an issue without inferring either.

    Args:
        issue (dict[str, Any]): GitHub issue payload.

    Returns:
        list[str]: Errors for a missing or unknown native type and for a missing label.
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
        int: 0 when the metadata is valid, 1 on validation errors, 2 when the
            event cannot be read or settled (fail closed).
    """
    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    if not event_path:
        print("GITHUB_EVENT_PATH is required")
        return 2
    try:
        event = item_event.load_event(event_path)
    except RuntimeError as error:
        print(f"Unable to read metadata event: {error}")
        return 2
    if isinstance(event.get("issue"), dict):
        subject = "Issue"
        errors = validate_issue(event["issue"])
    elif isinstance(event.get("pull_request"), dict):
        subject = "Pull request"
        try:
            item = item_event.current_pull_request(
                event,
                os.environ.get("GITHUB_TOKEN", ""),
                os.environ.get("GITHUB_REPOSITORY", ""),
                os.environ.get("ITEM_SETTLE_DELAY_SECONDS"),
            )
        except RuntimeError as error:
            print(f"Pull request metadata could not be settled (fail closed): {error}")
            return 2
        errors = validate_labels(item)
    else:
        print("Metadata event payload contains neither an issue nor a pull request")
        return 2
    for message in errors:
        print(f"{subject} metadata error: {message}")
    if errors:
        return 1
    print(f"{subject} metadata check passed (EG-DEV-31).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
