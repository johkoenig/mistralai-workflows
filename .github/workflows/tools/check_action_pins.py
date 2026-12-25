# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Action pinning check (EG-SEC-21).

Every `uses:` reference in workflow files must be pinned to a full 40-character
commit SHA (release version in a trailing comment is allowed and encouraged).
Mutable tags and branches are forbidden: a compromised action repository could
otherwise silently change the code your pipelines run. Local actions (`./…`)
are exempt.

Usage:
    python3 .github/workflows/tools/check_action_pins.py

Repo adaptation (owner decision 2026-12-25, consuming-repo issue #276): the pin
pattern additionally accepts sub-path actions (owner/repo/path@sha).
"""

import os
import re
import sys

WORKFLOWS_DIR = ".github/workflows"
USES_PATTERN = re.compile(r"^\s*-?\s*uses:\s*(\S+)", re.MULTILINE)
# Repo adaptation (documented deviation from the EG 1:1 script, owner decision
# 2026-12-25, consuming-repo issue #276): allow sub-path actions such as
# github/codeql-action/init@<sha> (the EG pattern allows only owner/repo@sha).
FULL_SHA_PIN = re.compile(r"^[\w.-]+/[\w.-]+(?:/[\w.-]+)*@[0-9a-f]{40}$")


def pin_errors(content: str) -> list[str]:
    """Return action pinning errors for one workflow document.

    Args:
        content (str): Workflow file content to scan for `uses:` references.

    Returns:
        list[str]: One error per action reference not pinned to a full 40-character commit SHA.
    """
    errors = []
    for match in USES_PATTERN.finditer(content):
        reference = match.group(1)
        if reference.startswith("./"):
            continue  # local action, no remote pin possible
        if not FULL_SHA_PIN.match(reference):
            line = content[: match.start()].count("\n") + 1
            errors.append(f"line {line}: '{reference}' is not pinned to a full 40-character commit SHA (EG-SEC-21)")
    return errors


def main() -> int:
    """Scan all workflow files for unpinned action references.

    Returns:
        int: 0 when all references are pinned or no workflow directory exists, 1 on findings.
    """
    if not os.path.isdir(WORKFLOWS_DIR):
        print(f"SKIP: {WORKFLOWS_DIR} not found.")
        return 0
    errors = 0
    for name in sorted(os.listdir(WORKFLOWS_DIR)):
        if not name.endswith((".yml", ".yaml")):
            continue
        path = os.path.join(WORKFLOWS_DIR, name)
        with open(path, encoding="utf-8") as workflow_file:
            for error in pin_errors(workflow_file.read()):
                print(f"ERROR: {path}: {error}")
                errors += 1
    if errors:
        print(f"\n{errors} unpinned action reference(s) found. See EG-SEC-21.")
        return 1
    print("All action references are pinned to full commit SHAs (EG-SEC-21).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
