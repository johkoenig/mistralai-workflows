"""Preflight guards for the release pipeline (issue #95, stage 0).

Every check fails closed: on any violation the script prints the reasons as JSON
on stdout and exits 1, so the workflow step aborts with a clear message. The
main-CI check is the one exception to "fail immediately": a still-running main
CI run is waited on (up to MAX_CI_WAIT_S, default 600 s) so dispatching right
after a merge works; only a red/timed-out main CI blocks. The checks are pure
functions where possible, so they can be unit-tested with fakes (scripts under
.github/scripts are not covered by the pytest gates, but they are ruff-checked
and exercised locally before pushing).

Emits one JSON object on stdout, e.g.:
    {"ok": true, "checks": {...}, "open_release_pr": 96, "reasons": []}
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from typing import Any

# changelog entries are list items ("- ...") directly under a category heading
_ENTRY_RE = re.compile(r"^- ", re.MULTILINE)
# a released section heading, e.g. "## [0.5.0] - 2026-12-01"
_RELEASED_RE = re.compile(r"^## \[", re.MULTILINE)
# minimal semver tag shape used by this repo
_TAG_RE = re.compile(r"^v\d+\.\d+\.\d+$")


def unreleased_nonempty(changelog_md: str) -> bool:
    """Checks whether the `## Unreleased` section of a changelog carries any entry.

    Args:
        changelog_md: Path to CHANGELOG.md.

    Returns:
        True when at least one "- " entry exists between `## Unreleased` and the
        next released section (or EOF); False when the section is missing or empty.
    """
    with open(changelog_md, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    start = next((i for i, line in enumerate(lines) if line == "## Unreleased"), None)
    if start is None:
        return False
    for line in lines[start + 1 :]:
        if _RELEASED_RE.match(line):
            break
        if _ENTRY_RE.match(line):
            return True
    return False


def parse_next_version(current: str, bump: str) -> str:
    """Computes the next version from the current one and the bump type.

    Args:
        current: Current version string "X.Y.Z".
        bump: One of patch/minor/major.

    Returns:
        The next version string.

    Raises:
        ValueError: On a malformed current version or unknown bump.
    """
    parts = current.split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"malformed version {current!r}")
    major, minor, patch = (int(p) for p in parts)
    if bump == "major":
        return f"{major + 1}.0.0"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    if bump == "patch":
        return f"{major}.{minor}.{patch + 1}"
    raise ValueError(f"unknown bump {bump!r}")


def detect_bump_from_titles(titles: list[str], bump: str) -> str:
    """Maps merged PR titles to a bump type; an explicit bump wins.

    Args:
        titles: Merged PR titles since the last tag.
        bump: Requested bump ("auto" or explicit patch/minor/major).

    Returns:
        The effective bump: "major" when any title contains "breaking",
        "minor" when any title starts with "feat:" (and no explicit bump),
        otherwise "patch".
    """
    if bump != "auto":
        return bump
    if any("breaking" in title.lower() for title in titles):
        return "major"
    if any(title.startswith("feat:") for title in titles):
        return "minor"
    return "patch"


def gh_json(repo: str, *args: str) -> Any:
    """Runs `gh api`/`gh ... --json` and returns the parsed JSON.

    Args:
        repo: Repository in owner/name form.
        args: Arguments after the gh subcommand, e.g. ("pr", "list", "--json", ...).

    Returns:
        The parsed JSON output.

    Raises:
        RuntimeError: When gh exits non-zero.
    """
    env = {**os.environ, "GH_TOKEN": os.environ.get("GH_TOKEN", "")}
    result = subprocess.run(
        ["gh", *args, "--repo", repo],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {result.stderr.strip()}")
    return json.loads(result.stdout) if result.stdout.strip() else None


# run statuses that mean "not finished yet" - the guard waits for those
CI_WAIT_STATES = {"queued", "waiting", "requested", "pending", "in_progress"}


def main_ci_conclusion(repo: str, max_wait_s: int = 600) -> str:
    """Conclusion of the latest ci.yml run on main; waits while it is still running.

    Releases must only start from a healthy main. When the newest run is still in
    progress (typical right after a merge, when the dispatch is clicked at once),
    poll it until it completes instead of failing immediately; the wait is
    bounded by max_wait_s.

    Args:
        repo: Repository in owner/name form.
        max_wait_s: Maximum seconds to wait for a running main CI (0 = no wait).

    Returns:
        The conclusion ("success", "failure", ...), the status on timeout
        (e.g. "in_progress"), or "none" when no run exists yet.
    """
    deadline = time.monotonic() + max_wait_s
    while True:
        runs = gh_json(
            repo,
            "run",
            "list",
            "--branch",
            "main",
            "--workflow",
            "ci.yml",
            "--limit",
            "1",
            "--json",
            "conclusion,status",
        )
        if not runs:
            return "none"
        run = runs[0]
        status = str(run.get("status") or "")
        if status == "completed":
            return str(run.get("conclusion") or "none")
        if status not in CI_WAIT_STATES or time.monotonic() >= deadline:
            return status or "none"
        time.sleep(30)


def open_release_pr(repo: str) -> int | None:
    """Returns the number of an open PR labeled `release`, if any (idempotency).

    Args:
        repo: Repository in owner/name form.

    Returns:
        The PR number, or None when no open release PR exists.
    """
    prs = gh_json(
        repo,
        "pr",
        "list",
        "--state",
        "open",
        "--label",
        "release",
        "--json",
        "number",
    )
    return int(prs[0]["number"]) if prs else None


def tag_exists(version: str, tags: list[str]) -> bool:
    """Checks whether the tag `v<version>` already exists (pure check).

    Args:
        version: Version without the leading v, e.g. "0.5.1".
        tags: Existing tag names.

    Returns:
        True when `v<version>` is in tags.
    """
    return f"v{version}" in tags


def is_valid_tag(tag: str) -> bool:
    """Checks the repo's tag shape `vX.Y.Z` (pure check).

    Args:
        tag: Tag name to validate.

    Returns:
        True when the tag matches `v<major>.<minor>.<patch>`.
    """
    return bool(_TAG_RE.match(tag))


def run_guards(
    repo: str,
    changelog_md: str,
    force: bool,
    last_tag_age_days: int,
    min_age_days: int,
    version: str,
    tags: list[str],
    ci_conclusion: str,
    release_token_present: bool,
) -> dict[str, Any]:
    """Runs all preflight guards and returns the verdict as a JSON-able dict.

    Args:
        repo: Repository in owner/name form (used for the open-release-PR check).
        changelog_md: Path to CHANGELOG.md.
        force: Whether the monthly cadence guard is overridden.
        last_tag_age_days: Age of the last tag in days.
        min_age_days: Minimum age in days (monthly cadence).
        version: Computed next version (without v).
        tags: Existing tag names.
        ci_conclusion: Conclusion of the latest ci.yml run on main.
        release_token_present: Whether the RELEASE_TOKEN secret is set.

    Returns:
        Dict with "ok", per-check results, "open_release_pr" and "reasons".
    """
    checks: dict[str, Any] = {
        "cadence_ok": force or last_tag_age_days >= min_age_days,
        "unreleased_nonempty": unreleased_nonempty(changelog_md),
        "main_ci_green": ci_conclusion == "success",
        "tag_absent": not tag_exists(version, tags),
        "release_token_present": release_token_present,
    }
    reasons = [
        f"cadence: last tag is {last_tag_age_days}d old (< {min_age_days}d; use force=true)"
        if not checks["cadence_ok"]
        else "",
        "Unreleased section of CHANGELOG.md is empty - nothing to release"
        if not checks["unreleased_nonempty"]
        else "",
        (
            f"latest ci.yml run on main is {ci_conclusion!r}, not 'success'"
            + (
                " (still running - retry once it finishes)"
                if ci_conclusion
                in ("in_progress", "queued", "waiting", "requested", "pending")
                else ""
            )
        )
        if not checks["main_ci_green"]
        else "",
        f"tag v{version} already exists" if not checks["tag_absent"] else "",
        "repo secret RELEASE_TOKEN is missing (needed for the tag push; see OPERATIONS.md)"
        if not checks["release_token_present"]
        else "",
    ]
    return {
        "ok": all(checks.values()),
        "checks": checks,
        "open_release_pr": open_release_pr(repo),
        "reasons": [r for r in reasons if r],
    }


def main() -> None:
    """CLI entry point: runs run_guards with values from argv/env and prints JSON."""
    repo = os.environ["GITHUB_REPOSITORY"]
    result = run_guards(
        repo=repo,
        changelog_md=sys.argv[1] if len(sys.argv) > 1 else "CHANGELOG.md",
        force=os.environ.get("FORCE", "false") == "true",
        last_tag_age_days=int(os.environ.get("LAST_TAG_AGE_DAYS", "0")),
        min_age_days=int(os.environ.get("MIN_AGE_DAYS", "30")),
        version=os.environ["NEXT_VERSION"],
        tags=[t for t in os.environ.get("EXISTING_TAGS", "").split() if t],
        ci_conclusion=main_ci_conclusion(
            repo, max_wait_s=int(os.environ.get("MAX_CI_WAIT_S", "600"))
        ),
        release_token_present=bool(os.environ.get("RELEASE_TOKEN")),
    )
    print(json.dumps(result))
    if not result["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
