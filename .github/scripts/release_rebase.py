# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Rebase the maintenance flow chain onto a moved release branch (RC fixes).

Run by .github/workflows/release-finalize.yml (job rebase-chain) on every push to
release/vX.Y.Z while the branch is still in the RC phase (pyproject version X.Y.ZrcN).
An RC fix lands on the release branch via PR; this script then replays the flow branches
on top of the new release tip, so PR #A and PR #B pick the fix up automatically:

  maint/finalize-vX.Y.Z  rebase onto the release branch tip
  maint/bump-to-vX.Y.Z   rebase onto the NEW finalize tip - but only while its
                                PR is still open (not merged/finalized yet); otherwise
                                the fix must be cherry-picked to main manually

Pushes use --force-with-lease and authenticate with RELEASE_TOKEN via an
http.extraHeader (never a URL-embedded credential). Pure stdlib + git/gh CLI.
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run a command, streaming output; return the completed process.

    Args:
        *args (str): Command and arguments to run.
        check (bool): Whether to raise RuntimeError on non-zero exit code.

    Returns:
        subprocess.CompletedProcess[str]: The completed process.

    Raises:
        RuntimeError: When check is True and the command fails.
    """
    result = subprocess.run(list(args), capture_output=False, text=True, check=False)
    if check and result.returncode != 0:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(args)}")
    return result


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run git with the RELEASE_TOKEN auth header; return the completed process.

    Args:
        *args (str): Git arguments to run.
        check (bool): Whether to raise RuntimeError on non-zero exit code.

    Returns:
        subprocess.CompletedProcess[str]: The completed process.

    Raises:
        RuntimeError: When RELEASE_TOKEN is not set or the command fails.
    """
    token = os.environ.get("RELEASE_TOKEN", "")
    if not token:
        raise RuntimeError("RELEASE_TOKEN is not set")
    header = (
        "Authorization: Basic "
        + base64.b64encode(f"x-access-token:{token}".encode()).decode()
    )
    return run("git", "-c", f"http.extraHeader={header}", *args, check=check)


def branch_exists(name: str) -> bool:
    """Whether the branch exists on origin.

    Args:
        name (str): Branch name to check.

    Returns:
        bool: True when the branch exists on origin.
    """
    result = subprocess.run(
        ["git", "ls-remote", "--heads", "origin", f"refs/heads/{name}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return bool(result.stdout.strip())


def open_pr_number(head: str) -> str:
    """Number of the open PR with the given head branch, empty when none is open.

    Args:
        head (str): The head branch name.

    Returns:
        str: The PR number as a string, or empty when no PR is open.
    """
    result = subprocess.run(
        [
            "gh",
            "pr",
            "list",
            "--repo",
            os.environ["GITHUB_REPOSITORY"],
            "--state",
            "open",
            "--head",
            head,
            "--json",
            "number",
            "-q",
            ".[0].number // empty",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip()


def rebase_onto(branch: str, onto: str) -> None:
    """Rebase `branch` onto `onto` and force-push with lease; aborts cleanly on conflict.

    Args:
        branch (str): The branch to rebase.
        onto (str): The branch to rebase onto.

    Raises:
        RuntimeError: When the rebase fails (conflict or environment issue).
    """
    git("checkout", "-B", branch, f"origin/{branch}")
    result = run("git", "rebase", f"origin/{onto}", check=False)
    if result.returncode != 0:
        run("git", "rebase", "--abort", check=False)
        raise RuntimeError(
            f"rebase of {branch} onto {onto} failed (conflict or environment, e.g. "
            f"missing git identity - see the git output above); RC fixes must not "
            f"touch the pyproject version lines"
        )
    git("push", "--force-with-lease", "origin", f"{branch}:{branch}")
    print(f"rebased {branch} onto {onto} and pushed")


def main() -> int:
    """Rebase finalize (and bump while its PR is open) onto the release branch tip.

    Returns:
        int: Exit code 0.
    """
    release = os.environ["RELEASE_BRANCH"]
    finalize = os.environ["FINALIZE_BRANCH"]
    bump = os.environ["BUMP_BRANCH"]
    for name in (release, finalize, bump):
        git(
            "fetch",
            "origin",
            f"+refs/heads/{name}:refs/remotes/origin/{name}",
            check=False,
        )
    if not branch_exists(release):
        print(f"release branch {release} not found on origin - nothing to do")
        return 0
    if branch_exists(finalize):
        rebase_onto(finalize, release)
        git(
            "fetch",
            "origin",
            f"+refs/heads/{finalize}:refs/remotes/origin/{finalize}",
            check=False,
        )
    else:
        print(f"{finalize} does not exist yet (invoke still running) - skipping")
    if branch_exists(bump):
        pr = open_pr_number(bump)
        if pr:
            rebase_onto(bump, finalize)
            print(
                f"PR #{pr} (bump -> main) now carries the RC fix - no cherry-pick needed"
            )
        else:
            print(
                f"{bump} has no open PR (already merged/deleted) - the RC fix on "
                f"{release} must be cherry-picked to main manually"
            )
    else:
        print(
            f"{bump} does not exist (already merged and auto-deleted) - cherry-pick to main manually"
        )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"::error::{exc}")
        sys.exit(1)
