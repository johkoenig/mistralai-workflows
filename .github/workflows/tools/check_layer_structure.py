# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Enforce the layer structure of the pipeline tools (EG-COD-10).

Layer contract: production tools never import from the Test package — tests sit
above the tools and may import them. The check is language-specific; for Java
for example ArchUnit tests enforce the layer contracts.

Usage:
    python3 .github/workflows/tools/check_layer_structure.py
"""

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
TOOLS_DIR = ".github/workflows/tools"


def layer_errors(path: Path) -> list[str]:
    """Return one error per import of the Test package in a production tool.

    Args:
        path (Path): Production tool file to scan.

    Returns:
        list[str]: One message per violation with file, line, and imported module.
    """
    errors = []
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "Test" or alias.name.startswith("Test."):
                    errors.append(f"{path}:{node.lineno}: production tool must not import {alias.name} (EG-COD-10)")
        elif isinstance(node, ast.ImportFrom) and node.module and (node.module == "Test" or node.module.startswith("Test.")):
            errors.append(f"{path}:{node.lineno}: production tool must not import from {node.module} (EG-COD-10)")
    return errors


def main() -> int:
    """Scan the production pipeline tools for imports from the Test package.

    Returns:
        int: 0 when clean, 1 on violations.
    """
    errors = []
    for path in sorted((REPO_ROOT / TOOLS_DIR).glob("*.py")):
        errors.extend(layer_errors(path))
    for error in errors:
        print(f"ERROR: {error}")
    if errors:
        return 1
    print("Layer structure is enforced (EG-COD-10).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
