# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Prepare a release PR: final version in all pyprojects + changelog rollover.

Run locally on the release PR branch before pushing (see RELEASE.md): the five
pyproject.toml files (workspace root plus the four members - one project version
everywhere) get the plain final version `X.Y.Z`, and both changelogs roll
`## Unreleased` into `## [X.Y.Z] - YYYY-MM-DD` (empty categories stripped, link
definition inserted in sorted order). There is no release candidate and no
release/* branch: the release PR targets `main` directly, and the release-tag
workflow tags its merge commit on `main` after green CI.

The current versions of all five pyprojects must agree before the bump (one
project version everywhere); a disagreeing workspace is a contract violation and
aborts the run. Pure stdlib, so it is safe to run in CI and is covered by tests.
"""

from __future__ import annotations

import pathlib
import re
import sys
import tomllib
from datetime import UTC, datetime

PYPROJECTS = [
    pathlib.Path("pyproject.toml"),
    pathlib.Path("apps/worker/pyproject.toml"),
    pathlib.Path("packages/py/utils/pyproject.toml"),
    pathlib.Path("packages/py/cli/pyproject.toml"),
    pathlib.Path("packages/py/env/pyproject.toml"),
]
CHANGELOGS = [pathlib.Path("CHANGELOG.md"), pathlib.Path("CHANGELOG.de.md")]
REPO = "johkoenig/mistralai-workflows"
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
UNRELEASED_RE = re.compile(r"^## Unreleased$", re.MULTILINE)
VERSION_HEADING_RE = re.compile(r"^## \[(\d+\.\d+\.\d+)\]", re.MULTILINE)
LINK_DEF_RE = re.compile(r"^\[\d+\.\d+\.\d+\]: ", re.MULTILINE)
VERSION_LINE_RE = re.compile(r'^version = ".*"$', re.MULTILINE)


def current_versions() -> set[str]:
    """Read `project.version` from all five pyprojects; they must agree.

    Returns:
        set[str]: The single current version (one element).

    Raises:
        SystemExit: When a pyproject has no version or the versions disagree.
    """
    versions: set[str] = set()
    for path in PYPROJECTS:
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            version = data["project"]["version"]
        except (KeyError, tomllib.TOMLDecodeError) as error:
            raise SystemExit(
                f"{path}: no readable project.version ({error})"
            ) from error
        versions.add(version)
    if len(versions) != 1:
        raise SystemExit(
            f"pyprojects disagree on the project version: {sorted(versions)}; "
            "one project version everywhere (AGENTS.md)"
        )
    return versions


def bump_pyproject(version: str) -> None:
    """Set `version = "X.Y.Z"` in every pyproject.toml (root + members).

    Args:
        version (str): Version to set.

    Raises:
        SystemExit: When a pyproject has no version line.
    """
    for path in PYPROJECTS:
        text = path.read_text(encoding="utf-8")
        if not VERSION_LINE_RE.search(text):
            raise SystemExit(f"{path}: no version line found")
        path.write_text(
            VERSION_LINE_RE.sub(f'version = "{version}"', text, count=1),
            encoding="utf-8",
        )


def strip_empty_categories(lines: list[str]) -> list[str]:
    """Drop `###` category headers that have no entries, keeping one blank line around headings.

    Args:
        lines (list[str]): The lines of the changelog section.

    Returns:
        list[str]: The lines with empty categories removed.
    """
    out: list[str] = []
    i = 0
    while i < len(lines):
        if lines[i].startswith("### "):
            j = i + 1
            while j < len(lines) and lines[j].strip() == "":
                j += 1
            if (
                j >= len(lines)
                or lines[j].startswith("### ")
                or lines[j].startswith("## ")
            ):
                i = j
                continue
        out.append(lines[i])
        i += 1
    return out


def release_changelog(path: pathlib.Path, version: str, date: str) -> None:
    """Rename `## Unreleased` to the released heading, strip empty categories, add the link def.

    Args:
        path (pathlib.Path): Changelog file to modify.
        version (str): Released version "X.Y.Z".
        date (str): Release date in ISO format "YYYY-MM-DD".

    Raises:
        SystemExit: When the changelog is in an unexpected state.
    """
    text = path.read_text(encoding="utf-8")
    if not UNRELEASED_RE.search(text):
        raise SystemExit(f"{path}: no '## Unreleased' section found")
    if VERSION_HEADING_RE.search(text) and f"## [{version}]" in text:
        raise SystemExit(f"{path}: released heading for {version} already exists")
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line == "## Unreleased")
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    section = strip_empty_categories(lines[start + 1 : end])
    while section and section[0].strip() == "":
        section.pop(0)
    lines[start:end] = [f"## [{version}] - {date}", ""] + section
    text = "\n".join(lines) + "\n"
    link = f"[{version}]: https://github.com/{REPO}/releases/tag/v{version}"
    lines = text.splitlines()
    def_indices = [i for i, line in enumerate(lines) if LINK_DEF_RE.match(line)]
    if def_indices:
        first, last = def_indices[0], def_indices[-1]
        if def_indices != list(range(first, last + 1)):
            raise SystemExit(f"{path}: link definitions are not contiguous")
        # mdformat sorts reference definitions; insert the new one in sorted
        # order so the rollover output passes the mdformat gate unchanged.
        block = sorted([lines[i] for i in def_indices] + [link])
        lines[first : last + 1] = block
        text = "\n".join(lines) + "\n"
    else:
        text = text.rstrip("\n") + "\n\n" + link + "\n"
    path.write_text(text, encoding="utf-8")


def main() -> None:
    """Entry point: parse `X.Y.Z`, bump the five pyprojects + roll both changelogs.

    Raises:
        SystemExit: On invalid usage or a disagreeing workspace.
    """
    args = sys.argv[1:]
    if len(args) != 1 or not VERSION_RE.match(args[0]):
        raise SystemExit(f"usage: {sys.argv[0]} X.Y.Z")
    version = args[0]
    current_versions()
    date = datetime.now(UTC).date().isoformat()
    bump_pyproject(version)
    for changelog in CHANGELOGS:
        release_changelog(changelog, version, date)
    print(f"prepared release v{version} ({date}): 5 pyprojects + 2 changelogs")


if __name__ == "__main__":
    main()
