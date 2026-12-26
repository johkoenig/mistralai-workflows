# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Helpers for the release-finalize workflow (push events on release/* branches).

Subcommands:
  detect              read the project version from the root pyproject.toml and report
                      the release phase ("rc" | "final" | "invalid") + version to
                      GITHUB_OUTPUT (and stdout)
  notes X.Y.Z FILE    extract the `## [X.Y.Z] - <date>` section of CHANGELOG.md into FILE
                      (used as --notes-file for the GitHub release)
  milestone X.Y.Z     close the milestone titled X.Y.Z via the GitHub API (idempotent)
  health X.Y.Z        verify tag + release with sbom.spdx.json asset + closed milestone;
                      exits 1 with ::error:: lines on any gap

The tag/release creation itself (syft SBOM + `gh release create` with the SBOM asset in
the same call, so immutable releases accept it) lives in the workflow's shell steps; this
script keeps the parsing/API logic in one ruff-checked place. Pure stdlib + gh CLI.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys

VERSION_LINE_RE = re.compile(r'^version = "([^"]+)"$', re.MULTILINE)
RELEASED_HEADING_RE = re.compile(r"^## \[(\d+\.\d+\.\d+)\] - \d{4}-\d{2}-\d{2}$")


def gh(*args: str) -> str:
    """Run gh with GH_TOKEN/GH_REPO from the environment and return stdout; raise on failure.

    The repo is passed via the GH_REPO env var, not the --repo flag: `gh api` does not
    know --repo and would fail with "unknown flag: --repo".

    Args:
        *args (str): Arguments to pass to the gh command.

    Returns:
        str: The stdout of the gh command.

    Raises:
        RuntimeError: When gh exits with a non-zero return code.
    """
    env = {**os.environ, "GH_REPO": os.environ["GITHUB_REPOSITORY"]}
    result = subprocess.run(
        ["gh", *args],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    if result.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def project_version() -> str:
    """The `version` line of the root pyproject.toml.

    Returns:
        str: The project version.

    Raises:
        SystemExit: When no version line is found in pyproject.toml.
    """
    text = pathlib.Path("pyproject.toml").read_text(encoding="utf-8")
    match = VERSION_LINE_RE.search(text)
    if not match:
        raise SystemExit("pyproject.toml: no version line found")
    return match.group(1)


def detect() -> int:
    """Report the release phase of the checked-out commit (rc vs final).

    Returns:
        int: 0 when the phase is "rc" or "final", 1 when "invalid".
    """
    version = project_version()
    match = re.fullmatch(r"(\d+\.\d+\.\d+)(?:rc(\d+))?", version)
    if not match:
        phase = "invalid"
    else:
        phase = "rc" if match.group(2) else "final"
    out = os.environ.get("GITHUB_OUTPUT")
    lines = [f"phase={phase}", f"version={match.group(1) if match else version}"]
    print(f"release phase: {phase} (version {lines[1].split('=')[1]})")
    if out:
        with open(out, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    return 0 if phase in ("rc", "final") else 1


def notes(version: str, outfile: str) -> int:
    """Extract the changelog section `## [X.Y.Z] - <date>` into outfile.

    Args:
        version (str): The released version "X.Y.Z".
        outfile (str): Path to the output file.

    Returns:
        int: Exit code 0.

    Raises:
        SystemExit: When no released heading for the version is found.
    """
    lines = pathlib.Path("CHANGELOG.md").read_text(encoding="utf-8").splitlines()
    start = next(
        (
            i
            for i, line in enumerate(lines)
            if RELEASED_HEADING_RE.match(line) and f"[{version}]" in line
        ),
        None,
    )
    if start is None:
        raise SystemExit(f"CHANGELOG.md: no released heading for {version}")
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    section = lines[start:end]
    pathlib.Path(outfile).write_text(
        "\n".join(section).strip("\n") + "\n", encoding="utf-8"
    )
    print(f"release notes for v{version}: {len(section)} lines -> {outfile}")
    return 0


def milestone(version: str) -> int:
    """Close the milestone titled `X.Y.Z` (idempotent; missing milestone is a warning).

    Args:
        version (str): The milestone title "X.Y.Z".

    Returns:
        int: Exit code 0.
    """
    milestones = json.loads(
        gh("api", "repos/{owner}/{repo}/milestones?state=all&per_page=100")
    )
    match = next((m for m in milestones if m.get("title") == version), None)
    if match is None:
        print(f"::warning::no milestone titled {version} found - nothing to close")
        return 0
    if match.get("state") == "closed":
        print(f"milestone {version} already closed")
        return 0
    gh(
        "api",
        "-X",
        "PATCH",
        f"repos/{{owner}}/{{repo}}/milestones/{match['number']}",
        "-f",
        "state=closed",
    )
    print(f"closed milestone {version} (#{match['number']})")
    return 0


def health(version: str) -> int:
    """Verify tag, GitHub release with SBOM asset and closed milestone; fail loudly on gaps.

    Args:
        version (str): The released version "X.Y.Z".

    Returns:
        int: 0 when all checks pass, 1 on gaps.
    """
    tag = f"v{version}"
    gaps: list[str] = []
    remote = subprocess.run(
        ["git", "ls-remote", "origin", f"refs/tags/{tag}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if remote.returncode != 0 or not remote.stdout.strip():
        gaps.append(f"tag {tag} does not exist on origin")
    try:
        release = json.loads(gh("api", f"repos/{{owner}}/{{repo}}/releases/tags/{tag}"))
        assets = {a.get("name") for a in release.get("assets", [])}
        if "sbom.spdx.json" not in assets:
            gaps.append(
                f"release {tag} has no sbom.spdx.json asset (assets: {sorted(assets) or 'none'})"
            )
    except RuntimeError:
        gaps.append(f"no GitHub release for tag {tag}")
    milestones = json.loads(
        gh("api", "repos/{owner}/{repo}/milestones?state=all&per_page=100")
    )
    match = next((m for m in milestones if m.get("title") == version), None)
    if match is not None and match.get("state") != "closed":
        gaps.append(f"milestone {version} is still open")
    for gap in gaps:
        print(f"::error::{gap}")
    if gaps:
        return 1
    print(f"health ok: tag {tag}, release with SBOM asset, milestone {version} closed")
    return 0


def main() -> int:
    """CLI entry point dispatching on the subcommand.

    Returns:
        int: Exit code from the subcommand.

    Raises:
        SystemExit: On invalid usage.
    """
    if len(sys.argv) < 2:
        raise SystemExit(
            f"usage: {sys.argv[0]} detect|notes X.Y.Z FILE|milestone X.Y.Z|health X.Y.Z"
        )
    command = sys.argv[1]
    if command == "detect":
        return detect()
    if command == "notes" and len(sys.argv) == 4:
        return notes(sys.argv[2], sys.argv[3])
    if command == "milestone" and len(sys.argv) == 3:
        return milestone(sys.argv[2])
    if command == "health" and len(sys.argv) == 3:
        return health(sys.argv[2])
    raise SystemExit(
        f"usage: {sys.argv[0]} detect|notes X.Y.Z FILE|milestone X.Y.Z|health X.Y.Z"
    )


if __name__ == "__main__":
    sys.exit(main())
