# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors
"""Enforce complete code documentation over the pipeline tools (EG-COD-60).

Every package, class, method, and field carries a documentation block, and the
block is complete: methods document all input parameters, the return value,
and every exception that can be thrown. This gate runs two pinned scanners
over the pipeline tools in .github/workflows/tools and, in the root repository,
over the top-level tests directory:

- ruff with the pydocstyle rules (presence and format). Test methods are
  exempt from the presence rule D102 — their descriptive names carry the
  information; test modules, classes, and helpers are not exempt.
- pydoclint in Google style (completeness against the function signature:
  argument documentation with type hints, return documentation, and raises
  documentation). Short one-line docstrings are checked as well
  (--skip-checking-short-docstrings=False), and constructor documentation is
  allowed on __init__ (--allow-init-docstring=True) so the ruff presence rule
  D107 and pydoclint DOC301 do not conflict. The default exclude pattern is
  overridden because its .git alternative would also match the .github path
  component and silently skip every file under the tools directory.

Usage:
    python3 .github/workflows/tools/check_docstrings.py
"""

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
TOOLS_TARGET = ".github/workflows/tools"
TESTS_TARGET = "tests"
RUFF_RULES = ",".join(
    [
        "D100",
        "D101",
        "D102",
        "D103",
        "D104",
        "D105",
        "D106",
        "D107",
        "D200",
        "D201",
        "D202",
        "D204",
        "D205",
        "D209",
        "D210",
        "D300",
        "D301",
        "D400",
        "D403",
        "D415",
    ]
)
TEST_METHOD_IGNORE = "tests/*.py:D102"
# Overrides the pydoclint default (\.git|\.tox): the default would match the
# ".github" path component and skip every file. This pattern excludes .tox and
# real .git directories (path component) without touching .github.
PYDOCLINT_EXCLUDE = r"\.tox|(^|[/\\])\.git([/\\]|$)"


def run_scanner(command: list[str], name: str) -> int:
    """Run one documentation scanner and print its output.

    Args:
        command (list[str]): Scanner command line to execute.
        name (str): Scanner display name used in messages.

    Returns:
        int: 0 when clean, 1 on violations, 2 on scanner failure.
    """
    result = subprocess.run(command, capture_output=True, text=True, cwd=REPO_ROOT)
    output = (result.stdout + result.stderr).strip()
    if output:
        print(output)
    if result.returncode == 0:
        return 0
    if result.returncode == 1:
        return 1
    print(f"ERROR: {name} failed unexpectedly (exit {result.returncode}) (EG-COD-60)")
    return 2


def main() -> int:
    """Run both documentation scanners over the pipeline tools and the tests.

    Returns:
        int: 0 when clean, 1 on violations, 2 on scanner failure.
    """
    for module in ("ruff", "pydoclint"):
        if importlib.util.find_spec(module) is None:
            print(f"ERROR: {module} is not installed; install the pinned CI toolchain (requirements-ci.txt) (EG-COD-60)")
            return 2
    target = REPO_ROOT / ".github" / "workflows" / "tools"
    if not target.is_dir() or not any(target.glob("*.py")):
        print("SKIP: no pipeline tools found (EG-COD-60).")
        return 0
    targets = [TOOLS_TARGET]
    tests_target = REPO_ROOT / TESTS_TARGET
    if tests_target.is_dir() and any(tests_target.glob("*.py")):
        targets.append(TESTS_TARGET)
    worst = 0
    worst = max(
        worst,
        run_scanner(
            [sys.executable, "-m", "ruff", "check", "--isolated", "--select", RUFF_RULES, "--per-file-ignores", TEST_METHOD_IGNORE, *targets],
            "ruff",
        ),
    )
    worst = max(
        worst,
        run_scanner(
            [
                sys.executable,
                "-m",
                "pydoclint.main",
                "--style=google",
                "--skip-checking-short-docstrings=False",
                "--allow-init-docstring=True",
                "--exclude",
                PYDOCLINT_EXCLUDE,
                *targets,
            ],
            "pydoclint",
        ),
    )
    if worst == 0:
        print("Code documentation complete (EG-COD-60).")
    return worst


if __name__ == "__main__":
    sys.exit(main())
