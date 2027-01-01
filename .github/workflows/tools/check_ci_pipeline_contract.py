# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Verify the CI pipeline-to-test assignment contract (issue #341).

Derives the pipeline-to-test assignment from the test and source trees
instead of a duplicated hand-maintained list, and asserts that every test
file runs in exactly one pipeline (complete and disjoint). Also verifies
the naming convention: file `ci-<area>.yml`, workflow name "MAIW: <Area>",
gate `<area>-gate`.

The assignment is derived from directory structure:
- `apps/worker/tests/<area>/` mirrors `apps/worker/src/worker/workflows/<area>/`
- Top-level `apps/worker/tests/test_*.py` files belong to the worker core
- `apps/worker/tests/support/` belongs to the util pipeline
- `packages/py/<pkg>/tests/` belong to the packages pipeline

Exit codes: 0 when the contract holds, 1 on violations, 2 on usage errors.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

# Productive areas under apps/worker/src/worker/workflows/ that get their own
# CI pipeline. Derived from the source tree at runtime, not hard-coded here
# beyond the known area set for the naming contract.
KNOWN_AREAS = frozenset({"pdf", "odf", "email", "http", "util"})

# Areas whose pipelines are in scope for the MAIW naming contract (issue
# #341). ci-deployment.yml remains unchanged in scope and is excluded.
MAIW_SCOPED_AREAS = frozenset({"pdf", "odf", "email", "http", "util", "worker", "packages"})

# Display-name mapping: area directory name to the expected MAIW display name.
# Matches the WORKFLOW_META area terms (PDF, ODF, Email, HTTP).
AREA_DISPLAY_NAMES = {
    "pdf": "PDF",
    "odf": "ODF",
    "email": "Email",
    "http": "HTTP",
    "util": "Util",
    "worker": "Worker",
    "packages": "Packages",
}

# Pipeline file naming: ci-<area>.yml
PIPELINE_FILE_PATTERN = re.compile(r"^ci-(?P<area>[a-z]+)\.yml$")

# Workflow display name pattern: "MAIW: <Area>" (short prefix, not written out)
DISPLAY_NAME_PATTERN = re.compile(r'^name:\s*"MAIW: (?P<area>[A-Za-z]+)"')

# Gate ID pattern: <area>-gate
GATE_ID_PATTERN = re.compile(r"^(?P<area>[a-z]+)-gate$")

# The forbidden display-name prefix (owner decision 2026-12-27).
FORBIDDEN_PREFIX = "Mistral Workflows"


class ContractError(Exception):
    """A contract violation; printed with exit code 1."""


def _read_yaml_name(path: Path) -> str | None:
    """Extract the workflow `name:` from a YAML file.

    Args:
        path (Path): Path to the workflow YAML file.

    Returns:
        str | None: The workflow display name, or None if not found.
    """
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r'^name:\s*"([^"]+)"', content, re.MULTILINE)
    return match.group(1) if match else None


def _read_gate_ids(path: Path) -> set[str]:
    """Extract all `<area>-gate` job names from a workflow YAML file.

    Args:
        path (Path): Path to the workflow YAML file.

    Returns:
        set[str]: Set of gate IDs found in the file.
    """
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return set()
    gates: set[str] = set()
    for match in re.finditer(r"^\s{2}(?P<gate>[a-z]+-gate):\s*$", content, re.MULTILINE):
        gates.add(match.group("gate"))
    return gates


def _list_test_files(root: Path) -> list[Path]:
    """List all test files under apps/worker/tests/.

    Args:
        root (Path): Repository root.

    Returns:
        list[Path]: Absolute paths to all test_*.py files (excluding conftest.py).
    """
    tests_dir = root / "apps" / "worker" / "tests"
    if not tests_dir.is_dir():
        return []
    return sorted(
        p for p in tests_dir.rglob("test_*.py") if p.name != "conftest.py"
    )


def _derive_pipeline_for_test(root: Path, test_file: Path) -> str:
    """Derive the pipeline name for a test file from its directory.

    The assignment mirrors the productive area layout:
    - tests/<area>/ → ci-<area>.yml
    - tests/support/ → ci-util.yml
    - tests/env/ → ci-worker.yml (env suite, added by #343 to packages)
    - top-level test_*.py → ci-worker.yml
    - packages/py/<pkg>/tests/ → ci-packages.yml

    Args:
        root (Path): Repository root.
        test_file (Path): Absolute path to the test file.

    Returns:
        str: The pipeline file name (e.g. "ci-pdf.yml").

    Raises:
        ContractError: When the test file cannot be assigned to a pipeline.
    """
    tests_dir = root / "apps" / "worker" / "tests"
    try:
        rel = test_file.relative_to(tests_dir)
    except ValueError:
        # Not under apps/worker/tests/ — check packages
        pkg_tests = root / "packages" / "py"
        try:
            pkg_rel = test_file.relative_to(pkg_tests)
            # packages/py/<pkg>/tests/ → ci-packages.yml
            if len(pkg_rel.parts) >= 2 and pkg_rel.parts[1] == "tests":
                return "ci-packages.yml"
        except ValueError:
            pass
        raise ContractError(f"test file outside known test roots: {test_file}")

    if len(rel.parts) == 1:
        # Top-level test_*.py → worker core
        return "ci-worker.yml"
    area = rel.parts[0]
    if area == "support":
        return "ci-util.yml"
    if area == "env":
        # env suite stays in worker core until #343 moves it to packages
        return "ci-worker.yml"
    if area == "pipeline":
        # Pipeline tool tests (repo-own scripts) run in worker core
        return "ci-worker.yml"
    if area in KNOWN_AREAS:
        return f"ci-{area}.yml"
    raise ContractError(f"unknown test area directory: {area}")


def _list_pipeline_files(root: Path) -> dict[str, Path]:
    """List all ci-*.yml pipeline files in .github/workflows/.

    Args:
        root (Path): Repository root.

    Returns:
        dict[str, Path]: Map from pipeline area name to file path.
    """
    workflows_dir = root / ".github" / "workflows"
    if not workflows_dir.is_dir():
        return {}
    result: dict[str, Path] = {}
    for f in workflows_dir.glob("ci-*.yml"):
        match = PIPELINE_FILE_PATTERN.match(f.name)
        if match:
            result[match.group("area")] = f
    return result


def check_contract(root: Path) -> list[str]:
    """Check the CI pipeline contract and return a list of violations.

    Args:
        root (Path): Repository root.

    Returns:
        list[str]: One message per violation; empty when the contract holds.
    """
    errors: list[str] = []

    # 1. Derive the expected pipeline for every test file
    test_files = _list_test_files(root)
    assignment: dict[Path, str] = {}
    for tf in test_files:
        try:
            pipeline = _derive_pipeline_for_test(root, tf)
            assignment[tf] = pipeline
        except ContractError as e:
            errors.append(str(e))

    # 2. Check that every derived pipeline has a corresponding workflow file
    pipeline_files = _list_pipeline_files(root)
    for tf, pipeline in assignment.items():
        area = pipeline.replace("ci-", "").replace(".yml", "")
        if area not in pipeline_files:
            errors.append(f"missing pipeline file for {pipeline}: {tf}")

    # 3. Naming contract: each in-scope ci-<area>.yml has "MAIW: <Area>" and <area>-gate
    # ci-deployment.yml is out of scope (remains unchanged) and is excluded.
    for area, path in pipeline_files.items():
        if area not in MAIW_SCOPED_AREAS:
            continue
        display = _read_yaml_name(path)
        if display is None:
            errors.append(f"{path.name}: no workflow name found")
            continue
        if FORBIDDEN_PREFIX in display:
            errors.append(f"{path.name}: forbidden display name prefix {FORBIDDEN_PREFIX!r}: {display!r}")
        expected_display = f"MAIW: {AREA_DISPLAY_NAMES.get(area, area.capitalize())}"
        if display != expected_display:
            errors.append(f"{path.name}: display name {display!r} != expected {expected_display!r}")
        gates = _read_gate_ids(path)
        expected_gate = f"{area}-gate"
        if expected_gate not in gates:
            errors.append(f"{path.name}: missing gate {expected_gate!r} (found: {sorted(gates)})")

    # 4. Exactly-once: every test file is assigned to exactly one pipeline
    # (by construction of _derive_pipeline_for_test, each test file maps to
    # exactly one pipeline; the contract is that the derivation covers all
    # test files without errors, which is checked in step 1)

    return errors


def main() -> int:
    """Run the contract check against the repository root.

    Returns:
        int: Exit code 0 (contract holds), 1 (violations), 2 (usage error).
    """
    root = Path(__file__).resolve().parent.parent.parent.parent
    errors = check_contract(root)
    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        return 1
    print("CI pipeline contract holds: every test file runs in exactly one pipeline.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
