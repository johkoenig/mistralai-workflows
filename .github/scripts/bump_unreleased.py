# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Re-create the empty `## Unreleased` section and set the dev version after a release.

Run locally on the next-dev PR branch after the release PR has merged and the
release-tag workflow has tagged the release merge commit on main (see RELEASE.md):
`python .github/scripts/bump_unreleased.py`, optionally with RELEASE_VERSION set.
Idempotent: when an Unreleased section already exists and the pyprojects already
carry the dev version, nothing is changed and the script exits 0, so a re-run on
an already-bumped main is a no-op.

The released section `## [X.Y.Z] - YYYY-MM-DD` must already exist (the release PR
created it); the script inserts the empty Unreleased block with all six Keep a
Changelog categories directly above it. It also sets the PEP 440 development version
`X.Y.(Z+1).dev0` in all five pyproject.toml files (workspace root + four members - one
project version everywhere, see AGENTS.md), so main sorts between the last tag and the
next patch release. The released version is taken from RELEASE_VERSION (falls back to
the first `## [x.y.z]` heading in CHANGELOG.md).

Pure stdlib, no shell, so it is safe to run in CI and is covered by ruff/CodeQL.
"""

from __future__ import annotations

import os
import pathlib
import re
import sys

CHANGELOGS = [pathlib.Path("CHANGELOG.md"), pathlib.Path("CHANGELOG.de.md")]
PYPROJECTS = [
    pathlib.Path("pyproject.toml"),
    pathlib.Path("apps/worker/pyproject.toml"),
    pathlib.Path("packages/py/utils/pyproject.toml"),
    pathlib.Path("packages/py/cli/pyproject.toml"),
    pathlib.Path("packages/py/env/pyproject.toml"),
]
VERSION_LINE_RE = re.compile(r'^version = ".*"$', re.MULTILINE)
DEV_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

UNRELEASED_BLOCK = (
    "## Unreleased\n\n"
    "### Added\n\n"
    "### Changed\n\n"
    "### Deprecated\n\n"
    "### Removed\n\n"
    "### Fixed\n\n"
    "### Security\n\n"
)

VERSION_HEADING_RE = re.compile(
    r"^## \[(\d+\.\d+\.\d+)\] - \d{4}-\d{2}-\d{2}$", re.MULTILINE
)


def release_version() -> str:
    """The released version from RELEASE_VERSION, else the newest heading in CHANGELOG.md.

    Returns:
        str: The released version.

    Raises:
        SystemExit: When no released version heading is found in CHANGELOG.md.
    """
    env_version = os.environ.get("RELEASE_VERSION", "").strip().lstrip("v")
    if env_version:
        return env_version
    text = CHANGELOGS[0].read_text(encoding="utf-8")
    match = VERSION_HEADING_RE.search(text)
    if not match:
        raise SystemExit("no released version heading found in CHANGELOG.md")
    return match.group(1)


def bump_file(path: pathlib.Path, version: str) -> bool:
    """Insert the empty Unreleased block above `## [version]`; True when changed.

    Args:
        path (pathlib.Path): Changelog file to modify.
        version (str): Released version to insert above.

    Returns:
        bool: True when the file was changed, False when already present.

    Raises:
        SystemExit: When the released heading is not found in the file.
    """
    text = path.read_text(encoding="utf-8")
    if re.search(r"^## Unreleased$", text, re.MULTILINE):
        return False
    heading = f"## [{version}]"
    if heading not in text:
        raise SystemExit(f"{path}: released heading {heading!r} not found")
    path.write_text(
        text.replace(heading, UNRELEASED_BLOCK + heading, 1), encoding="utf-8"
    )
    return True


def dev_version(released: str) -> str:
    """The PEP 440 development version that follows a release: X.Y.(Z+1).dev0.

    Args:
        released (str): The released version "X.Y.Z".

    Returns:
        str: The development version "X.Y.(Z+1).dev0".

    Raises:
        SystemExit: When the released version is malformed.
    """
    match = DEV_VERSION_RE.match(released)
    if not match:
        raise SystemExit(f"malformed released version {released!r}")
    major, minor, patch = (int(g) for g in match.groups())
    return f"{major}.{minor}.{patch + 1}.dev0"


def bump_pyprojects(version: str) -> list[str]:
    """Set `version = "<dev>"` in every pyproject.toml; returns the changed paths.

    Args:
        version (str): Version to set in each pyproject.

    Returns:
        list[str]: The changed file paths.

    Raises:
        SystemExit: When a pyproject has no version line.
    """
    changed = []
    for path in PYPROJECTS:
        text = path.read_text(encoding="utf-8")
        if not VERSION_LINE_RE.search(text):
            raise SystemExit(f"{path}: no version line found")
        new = VERSION_LINE_RE.sub(f'version = "{version}"', text, count=1)
        if new != text:
            path.write_text(new, encoding="utf-8")
            changed.append(str(path))
    return changed


def main() -> int:
    """Bump changelogs + pyprojects; print what happened. Exit 0 unless the repo state is odd.

    Returns:
        int: Exit code 0.
    """
    version = release_version()
    changed = [str(p) for p in CHANGELOGS if bump_file(p, version)]
    changed += bump_pyprojects(dev_version(version))
    if changed:
        print(
            f"bump after v{version} -> {dev_version(version)}; changed: {', '.join(changed)}"
        )
    else:
        print("Unreleased section and dev version already present; nothing to bump")
    return 0


if __name__ == "__main__":
    sys.exit(main())
