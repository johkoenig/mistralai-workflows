# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Enforce distinct return types over the production pipeline tools (EG-COD-31).

Whenever a more specific datatype is available, it is used: a return annotation
must not be the top type `Any` or `object`, and must not be a bare
(unparameterized) generic. The check is language-specific and runs in the
opposite direction of EG-COD-30: it looks for a more precise or narrowed type
that fulfills the rule. Test doubles under Test/ are excluded — they may mirror
dynamic interfaces.

Usage:
    python3 .github/workflows/tools/check_return_types.py
"""

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
TOOLS_DIR = ".github/workflows/tools"
# Top-level names that make a return type non-distinct: the top types and bare generics.
BANNED_NAMES = frozenset({"Any", "object", "dict", "list", "tuple", "set", "frozenset", "Dict", "List", "Tuple", "Set", "FrozenSet"})


def return_type_errors(path: Path) -> list[str]:
    """Return one error per banned top-level return annotation in a Python file.

    Args:
        path (Path): Python file to scan.

    Returns:
        list[str]: One message per violation with file, line, and function name.
    """
    errors = []
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is not None:
            annotation = node.returns
            if isinstance(annotation, ast.Name):
                name = annotation.id
            elif isinstance(annotation, ast.Attribute):
                name = annotation.attr
            else:
                continue
            if name in BANNED_NAMES:
                errors.append(f"{path}:{node.lineno}: {node.name} must not return {name} (EG-COD-31)")
    return errors


def main() -> int:
    """Scan the production pipeline tools for banned return annotations.

    Returns:
        int: 0 when clean, 1 on violations.
    """
    errors = []
    for path in sorted((REPO_ROOT / TOOLS_DIR).glob("*.py")):
        errors.extend(return_type_errors(path))
    for error in errors:
        print(f"ERROR: {error}")
    if errors:
        return 1
    print("Return values use distinct types (EG-COD-31).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
