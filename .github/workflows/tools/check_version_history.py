# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Enforce version history integrity between base and head of a pull request (EG-DEV-12).

Adapted from the Engineering Guidelines 3.0.0 reference tool for this repository:
the project version is read from `pyproject.toml` (`project.version`, the
`project_version_source` declared in .eg.yaml) instead of `.eg.yaml`
`guidelines_version`, which for a consumer repository is the EG catalog version.

For every pull request the head version must never be lower than the base
version, including when the base carries a development version: a version
number must never decrease. When the pull request base carries a stable
version, the head must additionally carry a newer prerelease version, so work
continues directly with the next dev version after a release instead of
merging an unchanged or another stable version. A non-final base keeps the
established dev-to-dev and dev-to-stable release paths as long as the head is
not lower.

The version format follows EG-DEV-11 as used in this repository: PEP 440 with
a strict three-component core `MAJOR.MINOR.PATCH` and an optional `.devN`
development suffix. Final releases (suffix-less) outrank development releases
of the same core; development releases of the same core compare by their dev
number; the numeric core decides across different cores.

Unique and strictly ascending releases are enforced at tagging time by
`.github/scripts/release_tag.py` (`validate_tag_precedence`); this check
covers the pull-request base/head comparison.

Usage:
    python3 .github/workflows/tools/check_version_history.py <base-sha> <head-sha>
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
PYPROJECT = "pyproject.toml"

VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:\.dev(0|[1-9][0-9]*))?$")


class VersionError(Exception):
    """A fail-closed version parsing or comparison error."""


def parse_version(version: str) -> tuple[int, int, int, int | None]:
    """Parse a PEP 440 version into (major, minor, patch, dev_number).

    Args:
        version (str): Version string like "0.10.2" or "0.10.2.dev0".

    Returns:
        tuple[int, int, int, int | None]: (major, minor, patch, dev_number);
            dev_number is None for a final release.

    Raises:
        VersionError: When the version is malformed.
    """
    match = VERSION_RE.match(version)
    if match is None:
        raise VersionError(
            f"invalid version {version!r}: expected MAJOR.MINOR.PATCH with optional .devN suffix"
        )
    major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3))
    dev_str = match.group(4)
    dev = int(dev_str) if dev_str is not None else None
    return (major, minor, patch, dev)


def compare_versions(left: str, right: str) -> int:
    """Compare two versions under PEP 440 precedence (EG-DEV-11 subset).

    The numeric MAJOR.MINOR.PATCH core compares first. For the same core, a
    final release (no .devN suffix) outranks every development release;
    development releases compare by their dev number.

    Args:
        left (str): First version to compare.
        right (str): Second version to compare.

    Returns:
        int: -1 when left precedes right, 0 when equal, 1 when left follows right.
    """
    l_major, l_minor, l_patch, l_dev = parse_version(left)
    r_major, r_minor, r_patch, r_dev = parse_version(right)
    left_core = (l_major, l_minor, l_patch)
    right_core = (r_major, r_minor, r_patch)
    if left_core != right_core:
        return -1 if left_core < right_core else 1
    if l_dev is None and r_dev is None:
        return 0
    if l_dev is None:
        return 1
    if r_dev is None:
        return -1
    if l_dev == r_dev:
        return 0
    return -1 if l_dev < r_dev else 1


def version_is_prerelease(version: str) -> bool:
    """Return whether a version is non-final (carries a .devN suffix).

    Args:
        version (str): Version to inspect.

    Returns:
        bool: True when the version has a .devN suffix.
    """
    return parse_version(version)[3] is not None


def read_version_at_rev(rev: str) -> str:
    """Read the project version from pyproject.toml at a git revision.

    Args:
        rev (str): Git revision (SHA, branch, or tag).

    Returns:
        str: The project.version string.

    Raises:
        VersionError: When the file cannot be read or has no valid version.
    """
    result = subprocess.run(
        ["git", "show", f"{rev}:{PYPROJECT}"],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    if result.returncode != 0:
        raise VersionError(f"cannot read {PYPROJECT} at {rev}: {result.stderr.strip()}")
    try:
        data = tomllib.loads(result.stdout)
        version = data["project"]["version"]
    except (KeyError, tomllib.TOMLDecodeError) as error:
        raise VersionError(f"{PYPROJECT}@{rev}: no readable project.version: {error}") from error
    if not isinstance(version, str):
        raise VersionError(f"{PYPROJECT}@{rev}: project.version is not a string")
    return version


def rollover_errors(base_version: str, head_version: str) -> list[str]:
    """Return errors when the head version violates version history integrity (EG-DEV-12).

    The head version must never be lower than the base version. When the base
    carries a stable (final) version, the head must additionally carry a newer
    prerelease version: after a release, work continues directly with the next
    dev version. An unchanged stable head, another stable head, or a head that
    is not newer fails. A non-final base keeps the dev-to-dev and dev-to-stable
    paths as long as the head is not lower.

    Args:
        base_version (str): Project version at the pull request base.
        head_version (str): Project version at the pull request head.

    Returns:
        list[str]: One error message per violation, empty when valid.
    """
    try:
        comparison = compare_versions(head_version, base_version)
        base_is_prerelease = version_is_prerelease(base_version)
        head_is_prerelease = version_is_prerelease(head_version)
    except VersionError as error:
        return [f"invalid version for the history check: {error}"]
    if comparison < 0:
        return [
            f"pyproject.toml: head version {head_version!r} is lower than base version {base_version!r}. "
            f"Version numbers must never decrease (EG-DEV-12)."
        ]
    if base_is_prerelease:
        return []
    if not head_is_prerelease or comparison <= 0:
        return [
            f"pyproject.toml: base version {base_version!r} is stable, but head version {head_version!r} is not a newer "
            f"prerelease. After a release, work continues directly with the next dev version "
            f"(EG-DEV-11, EG-DEV-12): set project.version to the next dev version (for example a patch dev bump)."
        ]
    return []


def main() -> int:
    """Check version history integrity between base and head of a pull request.

    Returns:
        int: 0 when the version rollover and never-reduce comparison are valid,
            1 on rollover errors, 2 on usage or git errors.
    """
    if len(sys.argv) != 3:
        print("Usage: check_version_history.py <base-sha> <head-sha>")
        return 2
    base, head = sys.argv[1], sys.argv[2]
    try:
        base_version = read_version_at_rev(base)
        head_version = read_version_at_rev(head)
    except VersionError as error:
        print(f"ERROR: {error}")
        return 2
    errors = rollover_errors(base_version, head_version)
    for rollover_error in errors:
        print(f"ERROR: {rollover_error}")
    if errors:
        return 1
    print(f"Version history integrity check passed (base {base_version}, head {head_version}, EG-DEV-12).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
