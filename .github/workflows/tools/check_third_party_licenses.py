# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors
"""Verify that THIRD-PARTY-LICENSES.md lists every declared dependency (EG-LAW-21).

Every dependency declared in a git-tracked requirements file must appear in
THIRD-PARTY-LICENSES.md with its license and provenance. Package names are
matched with word boundaries so that `mdformat` does not match `mdformat-gfm`.
When no requirements file exists (for example in a fresh template project),
the check skips.

Usage:
    python3 .github/workflows/tools/check_third_party_licenses.py
"""

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
LICENSES_FILE = "THIRD-PARTY-LICENSES.md"


def declared_dependencies(text: str) -> list[str]:
    """Return the package names declared in a requirements file's content.

    Args:
        text (str): Content of a requirements file.

    Returns:
        list[str]: Package names without version specifiers, extras, or comments.
    """
    names = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name = re.split(r"[<>=!~\[]", stripped, maxsplit=1)[0].strip()
        if name:
            names.append(name)
    return names


def license_errors(dependencies: list[str], licenses_text: str) -> list[str]:
    """Return errors for dependencies missing from the licenses document.

    Args:
        dependencies (list[str]): Package names declared in the requirements files.
        licenses_text (str): Content of THIRD-PARTY-LICENSES.md.

    Returns:
        list[str]: One error per dependency not listed in the licenses document.
    """
    errors = []
    haystack = licenses_text.lower()
    for name in dependencies:
        pattern = re.compile(r"(?<![-\w])" + re.escape(name.lower()) + r"(?![-\w])")
        if not pattern.search(haystack):
            errors.append(f"dependency '{name}' is not listed in {LICENSES_FILE} (EG-LAW-21)")
    return errors


def main() -> int:
    """Check that every declared dependency is listed in THIRD-PARTY-LICENSES.md.

    Returns:
        int: 0 when all dependencies are listed or no requirements file exists, 1 on missing entries, 2 on git failure.
    """
    result = subprocess.run(
        ["git", "ls-files", "*requirements*.txt"], capture_output=True, text=True, cwd=REPO_ROOT
    )
    if result.returncode != 0:
        print(f"ERROR: git failed: {result.stderr.strip()}")
        return 2
    files = result.stdout.split()
    if not files:
        print("SKIP: no requirements files found (EG-LAW-21).")
        return 0
    licenses_path = REPO_ROOT / LICENSES_FILE
    if not licenses_path.is_file():
        print(f"ERROR: {LICENSES_FILE} is missing but requirements files exist (EG-LAW-21)")
        return 1
    licenses_text = licenses_path.read_text(encoding="utf-8")
    failures = 0
    for name in files:
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        for error in license_errors(declared_dependencies(text), licenses_text):
            print(f"ERROR: {error}")
            failures += 1
    if failures:
        return 1
    print(f"All declared dependencies are listed in {LICENSES_FILE} (EG-LAW-21).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
