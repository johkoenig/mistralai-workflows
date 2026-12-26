# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Extend EG-COD-60 over first-party productive code (issue #301).

Runs three checks over the scoped source trees given as command-line arguments:

1. An AST presence check: every module, class, function, and method — including
   private (``_``-prefixed) constructs that ruff's D1xx rules skip — carries a
   docstring, and every class documents its fields in an ``Attributes`` section.
2. ruff with the pydocstyle rules (format: D200/D205/D400/D415 etc.).
3. pydoclint in Google style (completeness against the function signature:
   argument documentation with type hints, return documentation, raises
   documentation, and class-attribute documentation with type hints).

Usage:
    python3 .github/scripts/check_docstrings_productive.py <source-tree>...
"""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from pathlib import Path

REPO_ROOT = (
    Path(__file__).resolve().parents[2]
)  # .github/scripts/<file>.py -> repository root

RUFF_RULES = "D200,D201,D202,D204,D205,D209,D210,D300,D301,D400,D403,D415"
# Overrides the pydoclint default (\.git|\.tox): the default would match the
# ".github" path component and skip every file. This pattern excludes .tox and
# real .git directories (path component) without touching .github.
PYDOCLINT_EXCLUDE = r"\.tox|(^|[/\\])\.git([/\\]|$)"


def _docstring_of(node: ast.AST) -> str | None:
    """Return the docstring of an AST node, or None when absent.

    Args:
        node (ast.AST): Module, class, or function node to inspect.

    Returns:
        str | None: The docstring text, or None when the node has none.
    """
    if isinstance(
        node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    ):
        return ast.get_docstring(node, clean=False)
    return None


def presence_errors(path: Path) -> list[str]:
    """Return one entry per construct missing a docstring in a Python file.

    Covers private constructs (ruff D1xx skips them) and class fields (a class
    with annotated attributes must document them in an Attributes section).

    Args:
        path (Path): Python file to scan.

    Returns:
        list[str]: Human-readable violation messages.
    """
    errors: list[str] = []
    try:
        relative = path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        relative = path.as_posix()
    tree = ast.parse(path.read_text(encoding="utf-8"))
    if not _docstring_of(tree):
        errors.append(f"{relative}:1: module has no docstring")
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            if not _docstring_of(node):
                errors.append(
                    f"{relative}:{node.lineno}: class {node.name} has no docstring"
                )
            else:
                fields = [
                    stmt.target.id
                    for stmt in node.body
                    if isinstance(stmt, ast.AnnAssign)
                    and isinstance(stmt.target, ast.Name)
                ]
                doc = _docstring_of(node) or ""
                if fields and "Attributes:" not in doc:
                    errors.append(
                        f"{relative}:{node.lineno}: class {node.name} has fields {fields}"
                        " but no Attributes section in its docstring"
                    )
        elif isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef)
        ) and not _docstring_of(node):
            errors.append(
                f"{relative}:{node.lineno}: function {node.name} has no docstring"
            )
    return errors


def run_scanner(command: list[str], name: str) -> int:
    """Run one documentation scanner and print its output.

    Args:
        command (list[str]): Scanner command line to execute.
        name (str): Scanner display name used in messages.

    Returns:
        int: 0 when clean, 1 on violations, 2 on scanner failure.
    """
    result = subprocess.run(
        command, check=False, capture_output=True, text=True, cwd=REPO_ROOT
    )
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
    """Run the presence, format, and completeness checks over the given trees.

    Returns:
        int: 0 when clean, 1 on violations, 2 on scanner failure or bad usage.
    """
    targets = sys.argv[1:]
    if not targets:
        print(
            "ERROR: usage: check_docstrings_productive.py <source-tree>... (EG-COD-60)"
        )
        return 2
    for module in ("ruff", "pydoclint"):
        if importlib.util.find_spec(module) is None:
            print(
                f"ERROR: {module} is not installed; install the pinned CI toolchain (EG-COD-60)"
            )
            return 2
    worst = 0
    for target in targets:
        for path in sorted((REPO_ROOT / target).rglob("*.py")):
            for error in presence_errors(path):
                print(f"ERROR: {error} (EG-COD-60)")
                worst = max(worst, 1)
    worst = max(
        worst,
        run_scanner(
            [
                sys.executable,
                "-m",
                "ruff",
                "check",
                "--isolated",
                "--select",
                RUFF_RULES,
                *targets,
            ],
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
                "--arg-type-hints-in-docstring=True",
                "--exclude",
                PYDOCLINT_EXCLUDE,
                *targets,
            ],
            "pydoclint",
        ),
    )
    if worst == 0:
        print(
            "Code documentation complete over productive code (EG-COD-60, issue #301)."
        )
    return worst


if __name__ == "__main__":
    sys.exit(main())
