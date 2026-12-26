# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Triage assistant for issue metadata (EG-DEV-31, #161, #166).

GitHub cannot require native types or labels at issue creation, so a failing
metadata check only produces confusing failure emails. Instead this bot labels
untriaged issues with `needs-triage` and posts an explanatory comment, and
removes the label again once the metadata is complete. An issue is complete
when it carries a native type (Bug, Feature, or Task — GitHub-defined and not
customizable) and at least one label other than `needs-triage`; labels are
arbitrary and every label counts except the triage marker itself. Triage never
fails on content or API errors (warnings only, no failure emails); a missing
GitHub token is a configuration error and fails fast with the required
permission.

When the triage label is removed (#166), the bot rewrites its own guidance
comment into a completion notice instead of leaving it unchanged. New guidance
comments carry an invisible marker; only marked comments are rewritten, so
historical comments stay untouched (no migration). The marker is removed from
the rewritten body, and the comment is rewritten before the label is deleted,
which makes a cancelled run safe to retry.

Usage (GitHub Actions, issues events):
    GITHUB_TOKEN=... python3 .github/workflows/tools/issue_triage_bot.py

Environment:
    TRIAGE_DELAY_SECONDS  Optional delay before re-fetching the current issue
                          state (default 0); applies only to `opened`,
                          `unlabeled`, and `untyped` events, which can be
                          followed by an immediate metadata change.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any

NATIVE_TYPES = frozenset({"Bug", "Feature", "Task"})
TRIAGE_LABEL = "needs-triage"
DELAY_ACTIONS = frozenset({"opened", "unlabeled", "untyped"})
API_TIMEOUT_SECONDS = 30
BOT_LOGIN = "github-actions[bot]"
MARKER = "<!-- eg-dev-31-triage -->"

COMMENT = (
    "Thanks for opening this issue! Per EG-DEV-31 every issue carries a native type "
    "(Bug, Feature, or Task) and at least one label other than `needs-triage`. Until a "
    "maintainer sets them, this issue carries the `needs-triage` label; it is removed "
    "automatically once the metadata is complete.\n\n" + MARKER
)
COMPLETION_COMMENT = (
    "Metadata complete: native type and at least one label are set - `needs-triage` "
    "has been removed automatically. (EG-DEV-31)"
)


def label_names(issue: dict[str, Any]) -> set[str]:
    """Return the label names of an issue payload.

    Args:
        issue (dict[str, Any]): GitHub issue payload as parsed from JSON.

    Returns:
        set[str]: Names of the labels attached to the issue, empty when the
            payload carries no label list.
    """
    names: set[str] = set()
    labels = issue.get("labels")
    if isinstance(labels, list):
        for entry in labels:
            if isinstance(entry, dict):
                name = entry.get("name")
                if isinstance(name, str):
                    names.add(name)
    return names


def metadata_complete(issue: dict[str, Any]) -> bool:
    """Check native type and at least one label other than the triage marker.

    Args:
        issue (dict[str, Any]): GitHub issue payload as parsed from JSON.

    Returns:
        bool: True when the issue carries a native type from NATIVE_TYPES and
            at least one label other than `needs-triage`.
    """
    issue_type = issue.get("type")
    type_name = issue_type.get("name") if isinstance(issue_type, dict) else None
    return type_name in NATIVE_TYPES and bool(label_names(issue) - {TRIAGE_LABEL})


def plan(issue: dict[str, Any]) -> tuple[str, bool]:
    """Return (label_action, post_comment) for an issue payload.

    label_action is "add", "remove", or "none"; post_comment is only true when
    the triage label is freshly added, so repeated events do not spam comments.

    Args:
        issue (dict[str, Any]): GitHub issue payload as parsed from JSON.

    Returns:
        tuple[str, bool]: (label_action, post_comment) where label_action is
            "add", "remove", or "none" and post_comment tells whether to post
            the triage guidance comment.
    """
    complete = metadata_complete(issue)
    marked = TRIAGE_LABEL in label_names(issue)
    if complete and marked:
        return ("remove", False)
    if not complete and not marked:
        return ("add", True)
    return ("none", False)


def api(method: str, path: str, token: str, repo: str, payload: dict[str, Any] | None = None) -> object | None:
    """Call the GitHub REST API; returns the parsed body and raises on HTTP errors.

    Args:
        method (str): HTTP method, for example "GET" or "POST".
        path (str): API path appended to the repository URL, for example "/issues/42".
        token (str): GitHub token used as the bearer credential.
        repo (str): Repository in "owner/name" form.
        payload (dict[str, Any] | None): JSON body to send, or None for no body.

    Returns:
        object | None: Parsed JSON response body, or None when the response is empty.
    """
    url = f"https://api.github.com/repos/{repo}{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=API_TIMEOUT_SECONDS) as response:
        body = response.read().decode()
    return json.loads(body) if body else None


def rewrite_completion_comments(number: int, token: str, repo: str) -> None:
    """Rewrite marked guidance comments into a completion notice.

    Lists the issue comments and updates each comment written by this bot that
    still carries the triage marker. The marker is removed from the rewritten
    body so a comment is never rewritten twice. Comments without the marker
    (including all historical posts) stay untouched. Failures are warnings
    only, following the never-fail design of the triage bot.

    Args:
        number (int): Issue number whose comments are rewritten.
        token (str): GitHub token used as the bearer credential.
        repo (str): Repository in "owner/name" form.
    """
    try:
        comments = api("GET", f"/issues/{number}/comments?per_page=100", token, repo)
        if not isinstance(comments, list):
            return
        for entry in comments:
            if not isinstance(entry, dict):
                continue
            user = entry.get("user")
            login = user.get("login") if isinstance(user, dict) else None
            body = entry.get("body")
            comment_id = entry.get("id")
            if login == BOT_LOGIN and isinstance(body, str) and MARKER in body and isinstance(comment_id, int):
                api("PATCH", f"/issues/comments/{comment_id}", token, repo, {"body": COMPLETION_COMMENT})
                print(f"Rewrote guidance comment {comment_id} on issue #{number}: metadata complete.")
    except Exception as error:  # noqa: BLE001 - trust boundary: report and never fail the workflow
        print(f"WARNING: could not rewrite guidance comment on issue #{number}: {type(error).__name__}: {error}")


def main() -> int:
    """Run the triage bot against the current issues event payload.

    Configuration errors (missing token or event context) fail fast with a
    clear message naming the required permission; triage itself never fails.

    Returns:
        int: 0 for triage outcomes and warnings, 2 on configuration errors.

    Raises:
        urllib.error.HTTPError: Re-raised when creating the triage label fails
            with a status other than 422 (label already exists); the outer
            exception handler downgrades it to a warning and exit code 0.
    """
    token = os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    if not token or not repo:
        print(
            "ERROR: GitHub token missing. Set GITHUB_TOKEN with 'issues: write' permission "
            "(workflow permissions: issues: write) and GITHUB_REPOSITORY in this project."
        )
        return 2
    if not event_path:
        print("ERROR: GITHUB_EVENT_PATH is not set; run this bot from a GitHub Actions issues event.")
        return 2
    delay_raw = os.environ.get("TRIAGE_DELAY_SECONDS", "0")
    try:
        delay = float(delay_raw)
    except ValueError:
        print(f"ERROR: TRIAGE_DELAY_SECONDS must be a number, got {delay_raw!r}.")
        return 2
    if delay < 0:
        print(f"ERROR: TRIAGE_DELAY_SECONDS must not be negative, got {delay_raw!r}.")
        return 2
    try:
        with open(event_path, encoding="utf-8") as event_file:
            event = json.load(event_file)
        payload_issue = event.get("issue")
        if not isinstance(payload_issue, dict) or "number" not in payload_issue:
            print("SKIP: event payload contains no issue number.")
            return 0
        number = payload_issue["number"]
        # The settling delay covers only events that can be followed by an
        # immediate metadata change; label/type additions are already current
        # when their event fires and need no wait.
        if delay > 0 and event.get("action") in DELAY_ACTIONS:
            time.sleep(delay)
        # Decide on the current issue state, not on the event snapshot: the
        # payload reflects the moment the event fired, and delayed runs could
        # otherwise stamp needs-triage on issues whose metadata was set meanwhile.
        issue = api("GET", f"/issues/{number}", token, repo)
        if not isinstance(issue, dict):
            print(f"WARNING: could not re-fetch issue #{number}; skipping triage.")
            return 0
        action, comment = plan(issue)
        if action == "none":
            print("Issue metadata triage: nothing to do.")
            return 0
        if action == "add":
            try:
                api(
                    "POST",
                    "/labels",
                    token,
                    repo,
                    {
                        "name": TRIAGE_LABEL,
                        "color": "fbca04",
                        "description": "Issue metadata (native type and label) not set yet, EG-DEV-31",
                    },
                )
            except urllib.error.HTTPError as error:
                if error.code != 422:  # 422: label already exists
                    raise
            api("POST", f"/issues/{number}/labels", token, repo, {"labels": [TRIAGE_LABEL]})
            print(f"Added '{TRIAGE_LABEL}' to issue #{number}.")
        else:
            # Idempotent order (#166): rewrite the marked comment first, then
            # delete the label, so a cancelled run can be retried safely.
            rewrite_completion_comments(number, token, repo)
            api("DELETE", f"/issues/{number}/labels/{TRIAGE_LABEL}", token, repo)
            print(f"Removed '{TRIAGE_LABEL}' from issue #{number}: metadata complete.")
        if comment:
            api("POST", f"/issues/{number}/comments", token, repo, {"body": COMMENT})
            print(f"Posted triage guidance comment on issue #{number}.")
        return 0
    except Exception as error:  # noqa: BLE001 - trust boundary: report and never fail the workflow
        print(f"WARNING: triage bot could not complete: {type(error).__name__}: {error}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
