# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Architecture test for the E1 layer contract of the workflows package (EG-COD-10).

E1 (owner-confirmed 2026-12-25, issue #276): the workflows package is layered as
base ``util/`` (shared ops), above it ``steps/`` per area, and on top the
orchestrators and ``entrypoints``. Imports may only flow upward, never downward:

- Rule A: ``workflows/util/**`` (base) must not import area code or entrypoints.
- Rule B: ``workflows/<area>/steps/**`` (middle) must not import entrypoints or
  orchestrators. An orchestrator is an area-top module that imports its own
  area's steps (currently ``pdf/pdf_scanner_processor.py``).
- Rule C: area isolation — modules of one area must not import another area.

The test parses the real import graph with ``ast`` and fails on any downward
import, so a future refactor cannot silently invert the layering.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

PACKAGE_ROOT = Path(__file__).resolve().parent.parent / "src" / "worker"


def _module_name(relative: Path) -> str:
    """Return the dotted module name of a source file below the worker package."""
    parts = list(relative.parts)
    if parts[-1] == "__init__.py":
        parts = parts[:-1]
    else:
        parts[-1] = parts[-1][:-3]
    return "worker." + ".".join(parts)


def _imports_of(path: Path) -> set[str]:
    """Return the absolute module names imported by one source file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
    return modules


def _area_of(module: str) -> str | None:
    """Return the workflow area of a module name, or None outside the areas."""
    parts = module.split(".")
    if len(parts) >= 3 and parts[1] == "workflows" and parts[2] != "util":
        return parts[2]
    return None


def _is_steps(module: str) -> bool:
    """Return whether the module lives in an area's steps subpackage."""
    return ".steps." in module or module.endswith(".steps")


def _is_area_top(module: str) -> bool:
    """Return whether the module sits at an area's top level (not steps/util)."""
    parts = module.split(".")
    return (
        len(parts) == 4
        and parts[1] == "workflows"
        and parts[2] != "util"
        and parts[3] != "steps"
    )


def _collect_imports() -> dict[str, set[str]]:
    """Map every worker module to the absolute modules it imports."""
    imports: dict[str, set[str]] = {}
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        imports[_module_name(path.relative_to(PACKAGE_ROOT))] = _imports_of(path)
    return imports


def _orchestrators(imports: dict[str, set[str]]) -> set[str]:
    """Return area-top modules that import their own area's steps (orchestrators)."""
    orchestrators: set[str] = set()
    for module, imported in imports.items():
        if _is_area_top(module):
            area = _area_of(module)
            if area and any(
                i.startswith(f"worker.workflows.{area}.steps") for i in imported
            ):
                orchestrators.add(module)
    return orchestrators


def _layer_violations(imports: dict[str, set[str]]) -> list[str]:
    """Return one message per downward or cross-area import in the graph."""
    orchestrators = _orchestrators(imports)
    violations: list[str] = []
    for module, imported in imports.items():
        parts = module.split(".")
        for target in imported:
            if not target.startswith("worker."):
                continue
            is_util = len(parts) >= 3 and parts[1] == "workflows" and parts[2] == "util"
            util_imports_upward = (
                target.startswith("worker.workflows.")
                and not target.startswith("worker.workflows.util")
            ) or target.startswith("worker.entrypoints")
            if is_util and util_imports_upward:
                violations.append(f"rule A: {module} (util/base) imports {target}")
            steps_imports_entrypoints = _is_steps(module) and target.startswith(
                "worker.entrypoints"
            )
            if steps_imports_entrypoints:
                violations.append(f"rule B: {module} (steps) imports {target}")
            if _is_steps(module) and target in orchestrators:
                violations.append(
                    f"rule B: {module} (steps) imports orchestrator {target}"
                )
            source_area, target_area = _area_of(module), _area_of(target)
            if source_area and target_area and source_area != target_area:
                violations.append(
                    f"rule C: {module} ({source_area}) imports {target} ({target_area})"
                )
    return violations


def test_workflow_layers_follow_the_e1_contract() -> None:
    """The real import graph must not contain downward or cross-area imports."""
    imports = _collect_imports()
    assert imports, "no worker modules found - package root misconfigured"
    violations = _layer_violations(imports)
    assert not violations, "E1 layer contract violated:\n" + "\n".join(violations)


def test_orchestrator_detection_finds_the_pdf_orchestrator() -> None:
    """Guard the orchestrator heuristic itself (rule B depends on it)."""
    orchestrators = _orchestrators(_collect_imports())
    assert "worker.workflows.pdf.pdf_scanner_processor" in orchestrators
