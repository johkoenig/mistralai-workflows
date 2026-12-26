# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Preflight guards for the release-invoke pipeline (issue #95, release flow v2).

Every check fails closed: on any violation the script prints the reasons as JSON
on stdout and exits 1, so the workflow step aborts with a clear message. The
main-CI check is the one exception to "fail immediately": a still-running main
CI run is waited on (up to MAX_CI_WAIT_S, default 600 s) so dispatching right
after a merge works; only a red/timed-out main CI blocks. The former monthly
cadence guard (last tag >= 30 days old) was dropped in the v2 flow: releases are
initiated manually, whenever there is content. Content is measured as commits on
main since the last bump commit, not via the Unreleased changelog section - a
release may also consist only of dependency updates, which never land in the
changelog. The checks are pure functions where possible, so they can be
unit-tested with fakes (scripts under .github/scripts are not covered by the
pytest gates, but they are ruff-checked and exercised locally before pushing).

Emits one JSON object on stdout, e.g.:
    {"ok": true, "checks": {...}, "open_release_pr": 96, "reasons": []}
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
import time
import tomllib
from typing import Any

# minimal semver tag shape used by this repo
_TAG_RE = re.compile(r"^v\d+\.\d+\.\d+$")

# minimal PEP 440 dev version on main: X.Y.Z.devN
_DEV_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)\.dev\d+$")
# Conventional-Commits feat title, with or without a scope: "feat: ..." / "feat(scope): ..."
_FEAT_TITLE_RE = re.compile(r"^feat(\([^)]*\))?:")

# the five pyproject.toml files that always carry the same project version
PYPROJECT_PATHS = [
    "pyproject.toml",
    "apps/worker/pyproject.toml",
    "packages/py/utils/pyproject.toml",
    "packages/py/cli/pyproject.toml",
    "packages/py/env/pyproject.toml",
]


def last_bump_sha(repo_dir: str) -> str | None:
    """Returns the sha of the last bump commit on HEAD.

    The subject is `chore(release): bump to vX.Y.(Z+1).dev0`; historical bump
    commits without the scope (`chore: bump to ...`) are still recognized.

    The bump commit is the one the bump PR (PR #B) leaves on main right after a
    release; everything after it is new, unreleased work.

    Args:
        repo_dir (str): Path to the repository working tree (the `git -C` target).

    Returns:
        str | None: The commit sha, or None when no bump commit exists yet (before the first
        v2 release).
    """
    bump = subprocess.run(
        [
            "git",
            "-C",
            repo_dir,
            "log",
            "-1",
            "--format=%H",
            "--grep=^chore: bump to ",
            "--grep=^chore(release): bump to ",
            "HEAD",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return bump.stdout.strip() or None


def latest_release_tag(tags: list[str]) -> str:
    """Returns the semantically highest valid release tag, e.g. "v0.6.0".

    Release tags point at the final commit on `release/vX.Y.Z`, which is never
    merged into main, so the last release must be taken over ALL repo tags - not
    via `git describe`, which only sees tags reachable from HEAD. Tags are never
    rewritten or deleted (see RELEASE.md), so the highest one is the last release.

    Args:
        tags (list[str]): All tag names of the repository.

    Returns:
        str: The highest tag matching `v<major>.<minor>.<patch>`, or "" when none exists.
    """
    valid = [t for t in tags if is_valid_tag(t)]
    if not valid:
        return ""
    return max(valid, key=lambda t: tuple(int(p) for p in t[1:].split(".")))


def commits_since_last_bump(repo_dir: str) -> int:
    """Counts the commits on the checked-out ref since the last bump commit.

    The bump commit is the `chore(release): bump to vX.Y.(Z+1).dev0` commit that
    the bump PR (PR #B) leaves on main (historically without the scope);
    everything after it is new, unreleased work. When
    no bump commit exists yet (before the first v2 release), all commits count.

    Args:
        repo_dir (str): Path to the repository working tree (the `git -C` target).

    Returns:
        int: Number of commits in `<last bump>..HEAD` (all of HEAD when no bump exists).

    Raises:
        RuntimeError: When the underlying git call fails.
    """
    bump_sha = last_bump_sha(repo_dir)
    range_spec = f"{bump_sha}..HEAD" if bump_sha else "HEAD"
    count = subprocess.run(
        ["git", "-C", repo_dir, "rev-list", "--count", range_spec],
        capture_output=True,
        text=True,
        check=False,
    )
    if count.returncode != 0:
        raise RuntimeError(f"git rev-list failed: {count.stderr.strip()}")
    return int(count.stdout.strip())


def dev_base_from_pyprojects(repo_dir: str) -> str:
    """Reads the project dev version from the five pyproject.toml files.

    main always carries `X.Y.(Z+1).dev0` in all five pyproject.toml files (one
    project version everywhere), and that dev version IS the source for the next
    release number: patch -> X.Y.(Z+1), minor -> X.(Y+1).0, major -> (X+1).0.0.
    An aborted (ghost) release needs no special handling: its bump PR already
    moved the dev version past the never-released number.

    Args:
        repo_dir (str): Path to the repository working tree.

    Returns:
        str: The dev base version "X.Y.Z" (without the .devN suffix).

    Raises:
        ValueError: When the files disagree or none carries a dev version.
    """
    versions = []
    for rel in PYPROJECT_PATHS:
        path = pathlib.Path(repo_dir) / rel
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        versions.append(str(data["project"]["version"]))
    unique = set(versions)
    if len(unique) != 1:
        raise ValueError(f"pyproject versions disagree: {sorted(unique)}")
    match = _DEV_VERSION_RE.match(versions[0])
    if not match:
        raise ValueError(
            f"main must carry a PEP 440 dev version (X.Y.Z.devN) in all pyprojects, "
            f"found {versions[0]!r}"
        )
    return ".".join(match.groups())


def version_key(version: str) -> tuple[int, int, int]:
    """Sorts/compares plain "X.Y.Z" versions numerically.

    Args:
        version (str): Version string "X.Y.Z".

    Returns:
        tuple[int, int, int]: The (major, minor, patch) tuple.

    Raises:
        ValueError: On a malformed version.
    """
    parts = version.split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"malformed version {version!r}")
    return tuple(int(p) for p in parts)  # type: ignore[return-value]


def parse_next_version_from_dev(dev_base: str, bump: str) -> str:
    """Computes the next release version from the pyproject dev base and the bump.

    The dev base is the version main is developing towards (0.6.1.dev0 -> base
    0.6.1): patch releases exactly that number, minor/major go up from it.

    Args:
        dev_base (str): Dev base version "X.Y.Z" (pyproject version without .devN).
        bump (str): One of patch/minor/major.

    Returns:
        str: The next release version string.

    Raises:
        ValueError: On a malformed dev base or unknown bump.
    """
    major, minor, _patch = version_key(dev_base)
    if bump == "major":
        return f"{major + 1}.0.0"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    if bump == "patch":
        return dev_base
    raise ValueError(f"unknown bump {bump!r}")


def parse_next_version(current: str, bump: str) -> str:
    """Computes the next version from the current one and the bump type.

    Args:
        current (str): Current version string "X.Y.Z".
        bump (str): One of patch/minor/major.

    Returns:
        str: The next version string.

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
        titles (list[str]): Merged PR titles since the last tag.
        bump (str): Requested bump ("auto" or explicit patch/minor/major).

    Returns:
        str: The effective bump: "major" when any title contains "breaking",
        "minor" when any title is a feat title with or without a scope
        ("feat: ..." / "feat(scope): ...", and no explicit bump), otherwise
        "patch".
    """
    if bump != "auto":
        return bump
    if any("breaking" in title.lower() for title in titles):
        return "major"
    if any(_FEAT_TITLE_RE.match(title) for title in titles):
        return "minor"
    return "patch"


def gh_json(repo: str, *args: str) -> Any:
    """Runs `gh api`/`gh ... --json` and returns the parsed JSON.

    Args:
        repo (str): Repository in owner/name form.
        *args (str): Arguments after the gh subcommand, e.g. ("pr", "list", "--json", ...).

    Returns:
        Any: The parsed JSON output.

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
        repo (str): Repository in owner/name form.
        max_wait_s (int): Maximum seconds to wait for a running main CI (0 = no wait).

    Returns:
        str: The conclusion ("success", "failure", ...), the status on timeout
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
        repo (str): Repository in owner/name form.

    Returns:
        int | None: The PR number, or None when no open release PR exists.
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
        version (str): Version without the leading v, e.g. "0.5.1".
        tags (list[str]): Existing tag names.

    Returns:
        bool: True when `v<version>` is in tags.
    """
    return f"v{version}" in tags


def is_valid_tag(tag: str) -> bool:
    """Checks the repo's tag shape `vX.Y.Z` (pure check).

    Args:
        tag (str): Tag name to validate.

    Returns:
        bool: True when the tag matches `v<major>.<minor>.<patch>`.
    """
    return bool(_TAG_RE.match(tag))


def run_guards(
    repo: str,
    repo_dir: str,
    force: bool,
    version: str,
    tags: list[str],
    ci_conclusion: str,
    release_token_present: bool,
) -> dict[str, Any]:
    """Runs all preflight guards and returns the verdict as a JSON-able dict.

    Args:
        repo (str): Repository in owner/name form (used for the open-release-PR check).
        repo_dir (str): Path to the repository working tree (commits-since-last-bump check).
        force (bool): Unused since the v2 flow dropped the cadence guard; kept for CLI compat.
        version (str): Computed next version (without v).
        tags (list[str]): Existing tag names.
        ci_conclusion (str): Conclusion of the latest ci.yml run on main.
        release_token_present (bool): Whether the RELEASE_TOKEN secret is set.

    Returns:
        dict[str, Any]: Dict with "ok", per-check results, "open_release_pr" and "reasons".
    """
    checks: dict[str, Any] = {
        "commits_since_last_bump": commits_since_last_bump(repo_dir) > 0,
        "main_ci_green": ci_conclusion == "success",
        "tag_absent": not tag_exists(version, tags),
        "release_token_present": release_token_present,
    }
    reasons = [
        "no commits on main since the last bump - nothing to release"
        if not checks["commits_since_last_bump"]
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
        repo_dir=sys.argv[1] if len(sys.argv) > 1 else ".",
        force=os.environ.get("FORCE", "false") == "true",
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
