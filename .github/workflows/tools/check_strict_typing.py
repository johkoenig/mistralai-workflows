# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors
"""Enforce strict typing over the pipeline tools (EG-COD-20).

Strict typing surfaces as many errors as possible in the IDE or at compile
time instead of at runtime. This gate runs mypy --strict (pinned in
requirements-ci.txt) over the pipeline tools in .github/workflows/tools and,
in the root repository, the top-level tests directory, and fails on any
violation. The mypy module
cache is redirected to a temporary directory so runs leave no artifacts in the
repository.

Usage:
    python3 .github/workflows/tools/check_strict_typing.py
"""

import importlib.util
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
TOOLS_TARGET = ".github/workflows/tools"
TESTS_TARGET = "tests"


def main() -> int:
    """Run mypy --strict over the pipeline tools directory and the tests.

    Returns:
        int: 0 when clean, 1 on typing violations, 2 on scanner failure.
    """
    if importlib.util.find_spec("mypy") is None:
        print("ERROR: mypy is not installed; install the pinned CI toolchain (requirements-ci.txt) (EG-COD-20)")
        return 2
    target = REPO_ROOT / ".github" / "workflows" / "tools"
    if not target.is_dir() or not any(target.glob("*.py")):
        print("SKIP: no pipeline tools found (EG-COD-20).")
        return 0
    targets = [TOOLS_TARGET]
    tests_target = REPO_ROOT / TESTS_TARGET
    if tests_target.is_dir() and any(tests_target.glob("*.py")):
        targets.append(TESTS_TARGET)
    with tempfile.TemporaryDirectory() as cache_dir:
        result = subprocess.run(
            [sys.executable, "-m", "mypy", "--strict", "--cache-dir", cache_dir, *targets],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
        )
    output = (result.stdout + result.stderr).strip()
    if output:
        print(output)
    if result.returncode == 0:
        print("Strict typing clean (EG-COD-20).")
        return 0
    if result.returncode == 1:
        return 1
    print(f"ERROR: mypy failed unexpectedly (exit {result.returncode}) (EG-COD-20)")
    return 2


if __name__ == "__main__":
    sys.exit(main())
