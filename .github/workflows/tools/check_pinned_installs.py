# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors
"""Verify that CI installs are hard-pinned (EG-COD-21).

Scans every git-tracked workflow file for install commands: `pip install`
package arguments must carry an `==` pin (installing from a requirements file
via `-r` is allowed; the requirements file itself is checked separately), and
`npx --yes <package>` must carry an `@<version>` pin. Every git-tracked
requirements file must pin each requirement with `==`.

Usage:
    python3 .github/workflows/tools/check_pinned_installs.py
"""

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
PIP_INSTALL = re.compile(r"\bpip(?:3)?\s+install\s+(?P<args>[^&|]+)")
NPX_INSTALL = re.compile(r"\bnpx\s+--yes\s+(?P<pkg>\S+)")
PINNED_NPX = re.compile(r".+@[0-9A-Za-z][0-9A-Za-z.\-]*$")


def check_workflow_text(text: str, name: str) -> list[str]:
    """Return pinning errors for one workflow file's content.

    Args:
        text (str): Workflow file content to scan for install commands.
        name (str): Repository-relative POSIX path of the file, used in findings.

    Returns:
        list[str]: One error per unpinned `pip install` package or `npx --yes` package.
    """
    errors = []
    for line in text.splitlines():
        pip_match = PIP_INSTALL.search(line)
        if pip_match:
            args = pip_match.group("args").split()
            from_file = any(arg.startswith(("-r", "--requirement")) for arg in args)
            packages = [arg for arg in args if not arg.startswith("-")]
            if not from_file:
                for package in packages:
                    if "==" not in package:
                        errors.append(f"{name}: unpinned pip install: {package}")
        npx_match = NPX_INSTALL.search(line)
        if npx_match:
            package = npx_match.group("pkg")
            if not PINNED_NPX.match(package):
                errors.append(f"{name}: unpinned npx install: {package}")
    return errors


def check_requirements_text(text: str, name: str) -> list[str]:
    """Return pinning errors for one requirements file's content.

    Args:
        text (str): Requirements file content to scan line by line.
        name (str): Repository-relative POSIX path of the file, used in findings.

    Returns:
        list[str]: One error per requirement that is not hard-pinned with `==`.
    """
    errors = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "==" not in stripped:
            errors.append(f"{name}: requirement is not hard-pinned with ==: {stripped}")
    return errors


def main() -> int:
    """Check workflow install commands and requirements files for hard pins.

    Returns:
        int: 0 when every install is hard-pinned, 1 on findings, 2 on git failure.
    """
    result = subprocess.run(
        ["git", "ls-files", "*.yml", "*.yaml", "*requirements*.txt"],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    if result.returncode != 0:
        print(f"ERROR: git failed: {result.stderr.strip()}")
        return 2
    failures = 0
    for name in result.stdout.split():
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        if name.endswith((".yml", ".yaml")):
            errors = check_workflow_text(text, name)
        else:
            errors = check_requirements_text(text, name)
        for error in errors:
            print(f"ERROR: {error}")
            failures += 1
    if failures:
        return 1
    print("All CI installs are hard-pinned (EG-COD-21).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
