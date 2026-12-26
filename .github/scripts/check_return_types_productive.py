# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Extend EG-COD-31 over first-party productive code (issue #276).

Runs the same AST check as the adopted EG script
(.github/workflows/tools/check_return_types.py): a return annotation must not be
the top type `Any`/`object` or a bare unparameterized generic. Scope: the
productive code (apps/worker/src, packages/py/*/src) plus the first-party
scripts (.github/scripts, tools).

Dynamic-boundary allowlist: functions whose honest return type is `Any` because
no more specific datatype is available (EG-COD-31 itself qualifies the rule with
"whenever a more specific datatype is available") - SDK/connector calls, JSON
parse boundaries, framework-dictated signatures. Each entry carries its reason;
the allowlist is a ratchet: an entry that no longer matches an actual finding
fails the check, and any new bare-top-type return annotation fails it as well.
Tracking issue: #300.

Usage:
    python3 .github/scripts/check_return_types_productive.py
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO_ROOT = (
    Path(__file__).resolve().parents[2]
)  # .github/scripts/<file>.py -> repository root
TARGETS = (
    "apps/worker/src",
    "packages/py/cli/src",
    "packages/py/env/src",
    "packages/py/utils/src",
    ".github/scripts",
    "tools",
)
# Top-level names that make a return type non-distinct (mirrors the EG script).
BANNED_NAMES = frozenset(
    {
        "Any",
        "object",
        "dict",
        "list",
        "tuple",
        "set",
        "frozenset",
        "Dict",
        "List",
        "Tuple",
        "Set",
        "FrozenSet",
    }
)
# Documented dynamic-boundary allowlist (issue #300): (relative path, function) -> reason.
ALLOWLIST: dict[tuple[str, str], str] = {
    (
        "apps/worker/src/worker/workflows/pdf/pdf_scanner_processor.py",
        "unwrap_child_result",
    ): "pass-through of the dynamic child-workflow handle result; no closed type available",
    (
        "apps/worker/src/worker/workflows/util/pdf_ops.py",
        "unwrap_tool_result",
    ): "tool-response unwrap boundary (JSON/SDK); no closed type available",
    (
        "apps/worker/src/worker/workflows/util/pdf_ops.py",
        "nc_call",
    ): "connector SDK call boundary; no closed type available",
    (
        "packages/py/env/src/env/_base.py",
        "_blank_is_unset",
    ): "pydantic mode=before validator signature is framework-dictated (Any in, Any out)",
    (
        "packages/py/env/src/env/_mistral_secrets.py",
        "_get",
    ): "JSON parse boundary; no closed type available",
    (
        ".github/scripts/release_guards.py",
        "gh_json",
    ): "JSON parse boundary; no closed type available",
}


def return_type_errors(path: Path) -> list[tuple[str, int, str, str]]:
    """Return one entry per banned top-level return annotation in a Python file.

    Args:
        path (Path): Python file to scan.

    Returns:
        list[tuple[str, int, str, str]]: List of (relative path, line, function name, banned name) tuples.
    """
    errors: list[tuple[str, int, str, str]] = []
    relative = path.relative_to(REPO_ROOT).as_posix()
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.returns is not None
        ):
            annotation = node.returns
            if isinstance(annotation, ast.Name):
                name = annotation.id
            elif isinstance(annotation, ast.Attribute):
                name = annotation.attr
            else:
                continue
            if name in BANNED_NAMES:
                errors.append((relative, node.lineno, node.name, name))
    return errors


def main() -> int:
    """Scan the first-party productive code for banned return annotations.

    Returns:
        int: 0 when clean (allowlist matches exactly), 1 on violations or stale entries.
    """
    findings: list[tuple[str, int, str, str]] = []
    for target in TARGETS:
        for path in sorted((REPO_ROOT / target).rglob("*.py")):
            findings.extend(return_type_errors(path))
    allowlist_hits: set[tuple[str, str]] = set()
    violations: list[str] = []
    for relative, lineno, function, name in findings:
        key = (relative, function)
        if key in ALLOWLIST:
            allowlist_hits.add(key)
            print(
                f"INFO: {relative}:{lineno}: {function} returns {name}"
                f" - allowlisted: {ALLOWLIST[key]}"
            )
        else:
            violations.append(
                f"{relative}:{lineno}: {function} must not return {name} (EG-COD-31)"
            )
    for relative, function in sorted(set(ALLOWLIST) - allowlist_hits):
        violations.append(
            f"{relative}: allowlist entry for {function} is stale (no matching finding)"
        )
    for violation in violations:
        print(f"ERROR: {violation}")
    if violations:
        return 1
    print(
        "Return values use distinct types over first-party code"
        f" (EG-COD-31, {len(allowlist_hits)} documented allowlist entries, issue #300)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
