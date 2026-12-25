# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors
"""Scan project files for authorship information outside allowed places (EG-SEC-12).

Authorship information (names and email addresses of contributors) appears only
in SPDX headers, in AUTHORS.md, in commit metadata and trailers (which are not
project files), and in the Deciders attribution line of architecture decision
records under docs/adr/. This gate scans every git-tracked text file for the
identities of human contributors, derived from the git author history, and
reports any occurrence outside those allowed places.

Usage:
    python3 .github/workflows/tools/check_authorship.py

Note: requires full git history (CI: actions/checkout with fetch-depth: 0).
"""

import re
import subprocess
import sys
from pathlib import Path

import check_authors

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
AUTHORS_FILE = "AUTHORS.md"
ADR_PREFIX = "docs/adr/"
DECIDERS_PATTERN = re.compile(r"^\s*[-*]?\s*deciders?\s*:", re.IGNORECASE)
SPDX_PATTERN = re.compile(r"SPDX-FileCopyrightText")


def identity_patterns(identities: list[tuple[str, str]]) -> list[tuple[str, re.Pattern[str]]]:
    """Compile search patterns for contributor names and email addresses.

    Args:
        identities (list[tuple[str, str]]): Distinct (name, email) pairs of human contributors.

    Returns:
        list[tuple[str, re.Pattern[str]]]: (identity, pattern) pairs to search for.
    """
    patterns = []
    for name, email in identities:
        patterns.append((name, re.compile(r"(?<![-\w])" + re.escape(name) + r"(?![-\w])")))
        if email:
            patterns.append((email, re.compile(re.escape(email))))
    return patterns


def allowed_location(name: str, line: str) -> bool:
    """Return whether a line is an allowed place for authorship information.

    Args:
        name (str): Repository-relative POSIX path of the scanned file.
        line (str): Content of the scanned line.

    Returns:
        bool: True when the line is exempt (SPDX header or ADR Deciders line).
    """
    if SPDX_PATTERN.search(line):
        return True
    if name.startswith(ADR_PREFIX) and DECIDERS_PATTERN.match(line):
        return True
    return False


def check_text(text: str, name: str, patterns: list[tuple[str, re.Pattern[str]]]) -> list[str]:
    """Return authorship findings for one file's content.

    Args:
        text (str): File content to scan.
        name (str): Repository-relative POSIX path of the file.
        patterns (list[tuple[str, re.Pattern[str]]]): (identity, pattern) pairs from identity_patterns.

    Returns:
        list[str]: One finding per line carrying authorship information.
    """
    errors = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if allowed_location(name, line):
            continue
        for identity, pattern in patterns:
            if pattern.search(line):
                errors.append(f"{name}:{lineno}: authorship information '{identity}' outside allowed places (EG-SEC-12)")
                break
    return errors


def main() -> int:
    """Scan all git-tracked text files for authorship outside allowed places.

    Returns:
        int: 0 when clean, 1 on findings, 2 on git failure.
    """
    try:
        identities = [
            (name, email)
            for name, email in check_authors.git_authors(REPO_ROOT)
            if check_authors.is_human_author(name, email)
        ]
    except RuntimeError as git_error:
        print(f"ERROR: git failed: {git_error} (EG-SEC-12)")
        return 2
    if not identities:
        print("No human contributor identities found; nothing to scan (EG-SEC-12).")
        return 0
    patterns = identity_patterns(identities)
    result = subprocess.run(["git", "ls-files"], capture_output=True, text=True, cwd=REPO_ROOT)
    if result.returncode != 0:
        print(f"ERROR: git failed: {result.stderr.strip()} (EG-SEC-12)")
        return 2
    failures = 0
    scanned = 0
    for name in result.stdout.split():
        if name == AUTHORS_FILE:
            continue
        try:
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary file, no text to scan
        scanned += 1
        for error in check_text(text, name, patterns):
            print(f"ERROR: {error}")
            failures += 1
    if failures:
        return 1
    print(f"No authorship information outside allowed places in {scanned} text files (EG-SEC-12).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
