# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Workflow hygiene checks (EG-SEC-22).

EG-SEC-22: every workflow declares a top-level `permissions:` block (least
privilege) and every actions/checkout step sets `persist-credentials: false`.

Line-based scanning without a YAML dependency, consistent with the other
workflow checks in this repository.

Usage:
    python3 .github/workflows/tools/check_workflow_hygiene.py --check permissions
"""

import os
import re
import sys

WORKFLOWS_DIR = ".github/workflows"

CHECKOUT_PATTERN = re.compile(r"^\s*-?\s*uses:\s*actions/checkout@", re.MULTILINE)


def permissions_errors(content: str) -> list[str]:
    """Return EG-SEC-22 errors for one workflow document.

    Args:
        content (str): Workflow file content to scan.

    Returns:
        list[str]: One error per violation (missing permissions block or checkout without persist-credentials: false).
    """
    errors = []
    if not re.search(r"^permissions:", content, re.MULTILINE):
        errors.append("missing top-level 'permissions:' block (EG-SEC-22)")
    lines = content.splitlines()
    for index, line in enumerate(lines):
        if CHECKOUT_PATTERN.match(line):
            window = "\n".join(lines[index : index + 5])
            if "persist-credentials: false" not in window:
                errors.append(f"actions/checkout without 'persist-credentials: false' near line {index + 1} (EG-SEC-22)")
    return errors


def workflow_files() -> list[str]:
    """Return the workflow file paths of this repository.

    Returns:
        list[str]: Sorted paths of the `.yml` and `.yaml` files in the workflows directory, empty when it is missing.
    """
    if not os.path.isdir(WORKFLOWS_DIR):
        return []
    return [
        os.path.join(WORKFLOWS_DIR, name)
        for name in sorted(os.listdir(WORKFLOWS_DIR))
        if name.endswith((".yml", ".yaml"))
    ]


def main() -> int:
    """Run the permissions hygiene check over all workflow files.

    Returns:
        int: 0 when all workflows are clean, 1 on findings, 2 on usage errors or when no workflow files exist.
    """
    if len(sys.argv) != 3 or sys.argv[1] != "--check" or sys.argv[2] != "permissions":
        print("Usage: check_workflow_hygiene.py --check permissions")
        return 2
    files = workflow_files()
    if not files:
        print(f"SKIP: no workflow files found in {WORKFLOWS_DIR} — check did not run.")
        return 2
    errors = 0
    for path in files:
        with open(path, encoding="utf-8") as workflow_file:
            content = workflow_file.read()
        for error in permissions_errors(content):
            print(f"ERROR: {path}: {error}")
            errors += 1
    if errors:
        print(f"\n{errors} workflow hygiene error(s) found.")
        return 1
    print("Workflow hygiene check passed (permissions, EG-SEC-22).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
