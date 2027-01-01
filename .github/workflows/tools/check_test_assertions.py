# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Verify that test assertions state concrete expectations (EG-COD-52).

Every bare ``assert`` statement in the repository's test files must compare
against a concrete expectation: equality, inequality, ordering, membership, or
identity with a concrete value. Truthy-only assertions and weak negative
checks (``is not None``, ``is not NaN``) do not count as defined expectations.
Tolerance comparisons such as ``abs(a - b) < epsilon`` count as positive.

The check parses each git-tracked ``tests/**/test_*.py`` file with the ast module
and inspects Assert nodes. unittest-style helpers (``self.assertEqual`` and
similar) are method calls, not bare asserts, and stay outside this check.

Usage:
    python3 .github/workflows/tools/check_test_assertions.py
"""

import ast
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
STRONG_OPERATORS = (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn)


def comparison_is_defined(operator: ast.cmpop, comparator: ast.expr) -> bool:
    """Return True when one comparison states a concrete expectation.

    Args:
        operator (ast.cmpop): Comparison operator of one comparison inside an assert.
        comparator (ast.expr): Right-hand expression of that comparison.

    Returns:
        bool: True for ordering, equality, membership, and identity comparisons with
            concrete values; False for weak negative checks (``is not None``,
            ``is not NaN``) and non-comparison operators.
    """
    if isinstance(operator, STRONG_OPERATORS):
        return True
    if isinstance(operator, (ast.Is, ast.IsNot)):
        if isinstance(comparator, ast.Constant) and comparator.value is None:
            return isinstance(operator, ast.Is)
        if isinstance(comparator, ast.Name) and comparator.id == "NaN":
            return False
        return True
    return False


def assertion_is_defined(assert_node: ast.Assert) -> bool:
    """Return True when a bare assert states a concrete expectation.

    Args:
        assert_node (ast.Assert): AST node of one bare assert statement.

    Returns:
        bool: True when at least one comparison inside the assert is defined;
            False for truthy-only asserts and asserts holding only weak negative
            comparisons.
    """
    compares = [node for node in ast.walk(assert_node.test) if isinstance(node, ast.Compare)]
    if not compares:
        return False
    for compare in compares:
        for operator, comparator in zip(compare.ops, compare.comparators):
            if comparison_is_defined(operator, comparator):
                return True
    return False


def find_weak_assertions(path: Path) -> list[str]:
    """Return one finding per weak assert statement in one test file.

    Args:
        path (Path): Test file to parse and inspect.

    Returns:
        list[str]: One message per assert without a concrete expectation, formatted
            with file and line; unparseable files are reported as findings too.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError) as error:
        return [f"{path}: unparseable test file: {error} (EG-COD-52)"]
    findings = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert) and not assertion_is_defined(node):
            findings.append(f"{path}:{node.lineno}: assert without concrete expectation (EG-COD-52)")
    return findings


def main() -> int:
    """Scan all git-tracked test files for weak assert statements.

    Returns:
        int: 0 when every bare assert states a concrete expectation, 1 on
            findings, 2 on git failure.
    """
    result = subprocess.run(["git", "ls-files", "tests/**/test_*.py"], capture_output=True, text=True, cwd=REPO_ROOT)
    if result.returncode != 0:
        print(f"ERROR: git failed: {result.stderr.strip()}")
        return 2
    failures = 0
    scanned = 0
    for name in result.stdout.split():
        for finding in find_weak_assertions(REPO_ROOT / name):
            print(f"ERROR: {finding}")
            failures += 1
        scanned += 1
    if failures:
        return 1
    print(f"No weak assertions found in {scanned} test files (EG-COD-52).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
