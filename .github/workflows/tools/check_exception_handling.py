# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Enforce that exceptions are never swallowed over the pipeline tools (EG-COD-40).

Runs the pinned ruff with the exception-safety rules over the tools in
.github/workflows/tools (including Test/): blind catches (BLE001) and
try-except-pass or try-except-continue without reporting (S110, S112). A
documented trust boundary exception carries `# noqa: BLE001` with its reason.

Usage:
    python3 .github/workflows/tools/check_exception_handling.py
"""

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
TOOLS_TARGET = ".github/workflows/tools"
RUFF_RULES = "BLE001,S110,S112"


def run_ruff(target: str) -> int:
    """Run ruff with the exception-safety rules over one target.

    Args:
        target (str): Directory or file to scan, absolute or relative to the repository root.

    Returns:
        int: ruff's exit code: 0 when clean, 1 on violations, other on scanner failure.
    """
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--select", RUFF_RULES, "--output-format=concise", target],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    if result.returncode not in (0, 1):
        print(f"ERROR: ruff failed unexpectedly (exit {result.returncode}) (EG-COD-40)")
    return result.returncode


def main() -> int:
    """Run the exception-safety scan over the tools including tests.

    Returns:
        int: 0 when clean, 1 on violations, other on scanner failure.
    """
    return run_ruff(TOOLS_TARGET)


if __name__ == "__main__":
    sys.exit(main())
