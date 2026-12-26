# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Set the final release version in all pyproject.toml files (commit 2 of the release flow).

Run by .github/workflows/release-invoke.yml on the `maint/finalize-vX.Y.Z` branch:
the release candidate version `X.Y.ZrcN` in all five pyproject.toml files (workspace root
plus the four members - one project version everywhere, see AGENTS.md) becomes the plain
final version `X.Y.Z`. The changelog is NOT touched: commit 1 of the release flow already
wrote the final `## [X.Y.Z] - YYYY-MM-DD` heading (decision: the heading is final directly,
the finalize commit only changes the pyproject versions).

Idempotent: when the pyprojects already carry the final version, nothing changes and the
script exits 0. Pure stdlib, safe to run in CI.
"""

from __future__ import annotations

import pathlib
import re
import sys

PYPROJECTS = [
    pathlib.Path("pyproject.toml"),
    pathlib.Path("apps/worker/pyproject.toml"),
    pathlib.Path("packages/py/utils/pyproject.toml"),
    pathlib.Path("packages/py/cli/pyproject.toml"),
    pathlib.Path("packages/py/env/pyproject.toml"),
]
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
VERSION_LINE_RE = re.compile(r'^version = ".*"$', re.MULTILINE)
RC_LINE_RE = re.compile(r'^version = "(\d+\.\d+\.\d+)rc\d+"$', re.MULTILINE)
CHANGELOG_HEADING_RE = re.compile(
    r"^## \[\d+\.\d+\.\d+\] - \d{4}-\d{2}-\d{2}$", re.MULTILINE
)


def finalize_pyprojects(version: str) -> list[str]:
    """Replace `X.Y.ZrcN` (or an already-final `X.Y.Z`) by `X.Y.Z` in every pyproject.

    Args:
        version (str): Final version without rc suffix, e.g. "0.6.0".

    Returns:
        list[str]: The paths that were changed.

    Raises:
        SystemExit: When a pyproject has an unexpected version or no version line.
    """
    changed = []
    for path in PYPROJECTS:
        text = path.read_text(encoding="utf-8")
        match = RC_LINE_RE.search(text)
        if match:
            if match.group(1) != version:
                raise SystemExit(
                    f"{path}: rc version {match.group(1)} does not match target {version}"
                )
            new = VERSION_LINE_RE.sub(f'version = "{version}"', text, count=1)
        else:
            version_match = VERSION_LINE_RE.search(text)
            if version_match is None:
                raise SystemExit(f"{path}: no version line found")
            current = version_match.group(0)
            if current == f'version = "{version}"':
                continue  # already final, idempotent no-op
            raise SystemExit(
                f"{path}: version line {current!r} is neither rc nor the target {version}"
            )
        path.write_text(new, encoding="utf-8")
        changed.append(str(path))
    return changed


def main() -> int:
    """Entry point: validate the version, check the changelog heading, finalize the pyprojects.

    Returns:
        int: Exit code 0.

    Raises:
        SystemExit: On invalid usage or missing changelog heading.
    """
    if len(sys.argv) != 2 or not VERSION_RE.match(sys.argv[1]):
        raise SystemExit(f"usage: {sys.argv[0]} X.Y.Z")
    version = sys.argv[1]
    changelog = pathlib.Path("CHANGELOG.md").read_text(encoding="utf-8")
    if not CHANGELOG_HEADING_RE.search(changelog) or f"## [{version}]" not in changelog:
        raise SystemExit(
            f"CHANGELOG.md: no released heading '## [{version}]' - run prepare_release.py first"
        )
    changed = finalize_pyprojects(version)
    if changed:
        print(
            f"finalized v{version} in {len(changed)} pyprojects: {', '.join(changed)}"
        )
    else:
        print(f"pyprojects already carry v{version}; nothing to finalize")
    return 0


if __name__ == "__main__":
    sys.exit(main())
