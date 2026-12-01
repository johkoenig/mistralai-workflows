"""Re-create the empty `## Unreleased` section in both changelogs after a release.

Run by .github/workflows/post_release.yaml on every tag push `vX.Y.Z` (job `bump`), after the
release PR has merged and the tag was pushed on its merge commit. Idempotent: when an
Unreleased section already exists, nothing is changed and the script exits 0, so a
re-run of the workflow or a hotfix tag on an already-bumped main is a no-op.

The released section `## [X.Y.Z] - YYYY-MM-DD` must already exist (the release PR
created it); the script inserts the empty Unreleased block with all six Keep a
Changelog categories directly above it. The version is taken from RELEASE_VERSION
(falls back to the first `## [x.y.z]` heading in CHANGELOG.md).

Pure stdlib, no shell, so it is safe to run in CI and is covered by ruff/CodeQL.
"""

from __future__ import annotations

import os
import pathlib
import re
import sys

CHANGELOGS = [pathlib.Path("CHANGELOG.md"), pathlib.Path("CHANGELOG.de.md")]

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
    """The released version from RELEASE_VERSION, else the newest heading in CHANGELOG.md."""
    env_version = os.environ.get("RELEASE_VERSION", "").strip().lstrip("v")
    if env_version:
        return env_version
    text = CHANGELOGS[0].read_text(encoding="utf-8")
    match = VERSION_HEADING_RE.search(text)
    if not match:
        raise SystemExit("no released version heading found in CHANGELOG.md")
    return match.group(1)


def bump_file(path: pathlib.Path, version: str) -> bool:
    """Insert the empty Unreleased block above `## [version]`; True when changed."""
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


def main() -> int:
    """Bump both changelogs; print what happened. Exit 0 always unless the repo state is odd."""
    version = release_version()
    changed = [str(p) for p in CHANGELOGS if bump_file(p, version)]
    if changed:
        print(
            f"Unreleased section re-created in: {', '.join(changed)} (after v{version})"
        )
    else:
        print("Unreleased section already present; nothing to bump")
    return 0


if __name__ == "__main__":
    sys.exit(main())
