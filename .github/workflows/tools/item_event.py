# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Settle pull request events before metadata validation (EG-DEV-31, #160, #163).

Pull request metadata (labels, body) is often set by the author immediately
after opening a pull request or right after a label is removed. The event
payload is a snapshot from the moment the event fired; validating it
immediately can fail although the metadata is set within seconds. This module
implements the settling window: on `opened` and `unlabeled` pull request
events, wait ITEM_SETTLE_DELAY_SECONDS and then re-fetch the current pull
request through the GitHub API. All other actions (`labeled`, `synchronize`,
`reopened`) use the event payload directly without sleeping. API and
configuration failures raise RuntimeError and are reported by the calling tool
as blocking errors (fail closed).

Usage (GitHub Actions, pull_request events):
    ITEM_SETTLE_DELAY_SECONDS=30 GITHUB_TOKEN=... python3 .github/workflows/tools/check_item_metadata.py

Environment:
    ITEM_SETTLE_DELAY_SECONDS  Optional delay in seconds before re-fetching the
                               current pull request on `opened` and `unlabeled`
                               events (default 0).
    GITHUB_TOKEN               Token with 'pull-requests: read'; needed only when
                               a re-fetch happens.
    GITHUB_REPOSITORY          Repository in "owner/name" form; needed only when
                               a re-fetch happens.
"""

import json
import time
import urllib.error
import urllib.request
from typing import Any

API_TIMEOUT_SECONDS = 30
SETTLE_ACTIONS = frozenset({"opened", "unlabeled"})


def load_event(event_path: str) -> dict[str, Any]:
    """Read and parse the GitHub event payload.

    Args:
        event_path (str): Path to the event JSON file from GITHUB_EVENT_PATH.

    Returns:
        dict[str, Any]: Parsed event payload.

    Raises:
        RuntimeError: When the file cannot be read, the JSON is invalid, or the
            payload is not a JSON object.
    """
    try:
        with open(event_path, encoding="utf-8") as event_file:
            event = json.load(event_file)
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Unable to read event payload: {type(error).__name__}") from error
    if not isinstance(event, dict):
        raise RuntimeError("Event payload is not a JSON object")
    return event


def settle_delay_seconds(raw: str | None) -> float:
    """Parse the settling delay configuration.

    Args:
        raw (str | None): Raw ITEM_SETTLE_DELAY_SECONDS value, None when unset.

    Returns:
        float: Non-negative delay in seconds, 0 when unset.

    Raises:
        RuntimeError: When the value is not a number or negative.
    """
    if raw is None:
        return 0.0
    try:
        delay = float(raw)
    except ValueError as error:
        raise RuntimeError(f"ITEM_SETTLE_DELAY_SECONDS must be a number, got {raw!r}") from error
    if delay < 0:
        raise RuntimeError(f"ITEM_SETTLE_DELAY_SECONDS must not be negative, got {raw!r}")
    return delay


def fetch_pull_request(number: int, token: str, repo: str) -> dict[str, Any]:
    """Re-fetch the current pull request through the GitHub API.

    Args:
        number (int): Pull request number.
        token (str): GitHub token with 'pull-requests: read'.
        repo (str): Repository in "owner/name" form.

    Returns:
        dict[str, Any]: Current pull request payload.

    Raises:
        RuntimeError: When the API call or the response parsing fails.
    """
    url = f"https://api.github.com/repos/{repo}/pulls/{number}"
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=API_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode())
    except (urllib.error.URLError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Unable to re-fetch pull request #{number}: {type(error).__name__}") from error
    if not isinstance(payload, dict):
        raise RuntimeError(f"Re-fetched pull request #{number} is not a JSON object")
    return payload


def current_pull_request(event: dict[str, Any], token: str, repo: str, delay_raw: str | None) -> dict[str, Any]:
    """Return the pull request to validate, settling `opened` and `unlabeled` events.

    On `opened` and `unlabeled` events with a positive delay, sleeps and
    re-fetches the current pull request so that labels and body set right
    after the event win over the event snapshot. All other actions return the
    event payload directly without sleeping or calling the API.

    Args:
        event (dict[str, Any]): GitHub event payload.
        token (str): GitHub token with 'pull-requests: read'.
        repo (str): Repository in "owner/name" form.
        delay_raw (str | None): Raw ITEM_SETTLE_DELAY_SECONDS value.

    Returns:
        dict[str, Any]: Pull request payload to validate.

    Raises:
        RuntimeError: On configuration errors (invalid delay, missing token or
            repository) and on API failures; callers fail closed.
    """
    pull_request = event.get("pull_request")
    if not isinstance(pull_request, dict):
        raise RuntimeError("Event payload contains no pull request")
    delay = settle_delay_seconds(delay_raw)
    if event.get("action") not in SETTLE_ACTIONS or delay <= 0:
        return pull_request
    number = pull_request.get("number")
    if not isinstance(number, int):
        raise RuntimeError("Event payload pull request has no number")
    if not token or not repo:
        raise RuntimeError(
            "GITHUB_TOKEN with 'pull-requests: read' and GITHUB_REPOSITORY are required "
            "to re-fetch a settled pull request after the settling delay"
        )
    time.sleep(delay)
    return fetch_pull_request(number, token, repo)
