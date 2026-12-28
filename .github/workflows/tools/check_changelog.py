# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Changelog structure and entry check (EG-DOC-41, Keep a Changelog).

Verifies that CHANGELOG.md follows Keep a Changelog: an Unreleased section
with the six categories (Added, Changed, Deprecated, Removed, Fixed, Security)
and release sections newest first under version-tag headings. Additionally,
entries in the Unreleased section and in releases newer than BASELINE_VERSION
must be short (at most two lines) and reference their ticket; older history is
grandfathered (baseline pattern, like the commitlint and AI-attribution
baselines).

Documented repository adaptation (upstream ticket
johkoenig/engineering-guidelines#212): a missing Unreleased section is only
accepted in the release state (see in_release_state); in every other state the
Unreleased requirement with all six categories remains enforced.

Usage:
    python3 .github/workflows/tools/check_changelog.py
"""

import re
import sys
import tomllib

CHANGELOG = "CHANGELOG.md"
CATEGORIES = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")
VERSION_HEADING = re.compile(r"^## \[(\d+)\.(\d+)\.(\d+)\]", re.MULTILINE)
SECTION_HEADING = re.compile(r"^## \[(.+)\]")
ISSUE_REF = re.compile(r"#\d+|/issues/\d+")
# Entries in releases newer than this version and in Unreleased are checked;
# older history is grandfathered. Remove the baseline once legacy history is gone.
BASELINE_VERSION = (1, 2, 0)
FINAL_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
DATED_VERSION_HEADING = re.compile(
    r"^## \[(\d+)\.(\d+)\.(\d+)\] - \d{4}-\d{2}-\d{2}", re.MULTILINE
)


def read_project_version() -> str | None:
    """Read the workspace project version from pyproject.toml.

    Returns:
        str | None: The project version, or None when it cannot be read.
    """
    try:
        with open("pyproject.toml", "rb") as handle:
            data = tomllib.load(handle)
        version = data["project"]["version"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return None
    return version if isinstance(version, str) else None


def in_release_state(content: str, project_version: str | None) -> bool:
    """Detect the release state of a changelog without an Unreleased section.

    The state is release-like only when the workspace carries a final (non-dev)
    project version and the newest dated release heading in the changelog
    matches it. In every other state the Unreleased requirement remains
    enforced.

    Args:
        content (str): Changelog content to scan.
        project_version (str | None): Explicit project version, or None to read
            it from pyproject.toml.

    Returns:
        bool: True when the changelog is in the release state.
    """
    version = project_version if project_version is not None else read_project_version()
    if version is None or not FINAL_VERSION_RE.match(version):
        return False
    headings = DATED_VERSION_HEADING.findall(content)
    if not headings:
        return False
    return ".".join(headings[0]) == version


def entry_errors(content: str) -> list[str]:
    """Return entry format errors for in-scope sections (EG-DOC-41).

    Entries in the Unreleased section and in releases newer than
    BASELINE_VERSION must be at most two lines and reference their ticket.

    Args:
        content (str): Changelog content to scan.

    Returns:
        list[str]: One error per entry that is too long or does not reference its ticket.
    """
    errors = []
    lines = content.splitlines()
    in_scope = False
    i = 0
    while i < len(lines):
        line = lines[i]
        heading = SECTION_HEADING.match(line)
        if heading:
            name = heading.group(1)
            if name.lower() == "unreleased":
                in_scope = True
            else:
                version = re.match(r"(\d+)\.(\d+)\.(\d+)", name)
                in_scope = version is not None and tuple(int(part) for part in version.groups()) > BASELINE_VERSION
            i += 1
            continue
        if in_scope and line.startswith("- "):
            entry_lines = 1
            j = i + 1
            while j < len(lines) and lines[j].startswith((" ", "\t")) and lines[j].strip():
                entry_lines += 1
                j += 1
            block = "\n".join(lines[i:j])
            if entry_lines > 2:
                errors.append(f"entry is {entry_lines} lines, at most two allowed: {line[:60]} (EG-DOC-41)")
            if not ISSUE_REF.search(block):
                errors.append(f"entry does not reference its ticket: {line[:60]} (EG-DOC-41)")
            i = j
            continue
        i += 1
    return errors


def changelog_errors(content: str, project_version: str | None = None) -> list[str]:
    """Return Keep-a-Changelog structure and entry errors for a changelog document.

    Args:
        content (str): Changelog content to validate.
        project_version (str | None): Explicit project version for the
            release-state detection, or None to read it from pyproject.toml.

    Returns:
        list[str]: Structure errors (missing Unreleased heading, missing categories, wrong version order) plus entry errors.
    """
    errors = []
    unreleased = re.search(r"^## \[?Unreleased\]?", content, re.MULTILINE)
    if not unreleased:
        if not in_release_state(content, project_version):
            errors.append("missing '## [Unreleased]' heading (EG-DOC-41)")
    else:
        first_release = VERSION_HEADING.search(content)
        section_end = first_release.start() if first_release else len(content)
        section = content[unreleased.end() : section_end]
        for category in CATEGORIES:
            if not re.search(rf"^### {category}\s*$", section, re.MULTILINE):
                errors.append(f"Unreleased section misses category '### {category}' (EG-DOC-41)")
    versions = [(int(major), int(minor), int(patch)) for major, minor, patch in VERSION_HEADING.findall(content)]
    if not versions:
        errors.append("no release version headings found (EG-DOC-41)")
    elif versions != sorted(versions, reverse=True):
        errors.append("release sections are not newest first (EG-DOC-41)")
    errors.extend(entry_errors(content))
    return errors


def main() -> int:
    """Check CHANGELOG.md against the Keep a Changelog structure.

    Returns:
        int: 0 when the changelog is valid, 1 on findings, 2 when the file cannot be read.
    """
    try:
        with open(CHANGELOG, encoding="utf-8") as changelog_file:
            content = changelog_file.read()
    except OSError as read_error:
        print(f"ERROR: cannot read {CHANGELOG}: {read_error}")
        return 2
    errors = changelog_errors(content)
    for error in errors:
        print(f"ERROR: {error}")
    if errors:
        return 1
    print("Changelog follows Keep a Changelog (EG-DOC-41).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
