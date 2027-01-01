# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the CI pipeline contract check (issue #341)."""

import importlib.util
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
SCRIPT = REPO_ROOT / ".github/workflows/tools/check_ci_pipeline_contract.py"


def _load_script(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def contract() -> Any:
    return _load_script("check_ci_pipeline_contract", SCRIPT)


def test_current_repository_satisfies_contract(contract: Any) -> None:
    assert contract.check_contract(REPO_ROOT) == []


def _make_synthetic_repo(
    tmp_path: Path,
    *,
    test_areas: dict[str, list[str]] | None = None,
    pipelines: dict[str, tuple[str, str]] | None = None,
) -> Path:
    """Build a minimal synthetic repo layout for contract testing.

    Args:
        tmp_path (Path): Temporary directory for the synthetic repo.
        test_areas (dict[str, list[str]] | None): Map from area directory to
            list of test file names. Defaults to a minimal valid layout.
        pipelines (dict[str, tuple[str, str]] | None): Map from area to
            (display_name, gate_id). Defaults to a minimal valid layout.

    Returns:
        Path: The synthetic repo root.
    """
    if test_areas is None:
        test_areas = {
            "pdf": ["test_pdf_example.py"],
            "odf": ["test_odf_example.py"],
            "email": ["test_email_example.py"],
            "http": ["test_http_example.py"],
            "util": ["test_util_example.py"],
        }
    if pipelines is None:
        pipelines = {
            "pdf": ("MAIW: PDF", "pdf-gate"),
            "odf": ("MAIW: ODF", "odf-gate"),
            "email": ("MAIW: Email", "email-gate"),
            "http": ("MAIW: HTTP", "http-gate"),
            "util": ("MAIW: Util", "util-gate"),
            "worker": ("MAIW: Worker", "worker-gate"),
            "packages": ("MAIW: Packages", "packages-gate"),
        }

    # Source tree: one directory per area under workflows/
    workflows_src = tmp_path / "apps" / "worker" / "src" / "worker" / "workflows"
    for area in ["pdf", "odf", "email", "http", "util"]:
        (workflows_src / area).mkdir(parents=True, exist_ok=True)
        (workflows_src / area / "__init__.py").write_text("", encoding="utf-8")

    # Test tree
    tests_dir = tmp_path / "apps" / "worker" / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    for area, files in test_areas.items():
        area_dir = tests_dir / area
        area_dir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            (area_dir / fname).write_text("# test\n", encoding="utf-8")
    # support/ for util pipeline
    (tests_dir / "support").mkdir(parents=True, exist_ok=True)
    (tests_dir / "support" / "http_clients.py").write_text("# fake\n", encoding="utf-8")

    # Pipeline files
    workflows_dir = tmp_path / ".github" / "workflows"
    workflows_dir.mkdir(parents=True, exist_ok=True)
    for area, (display, gate) in pipelines.items():
        content = (
            f'name: "{display}"\n\n'
            f"jobs:\n"
            f"  {gate}:\n"
            f"    name: {gate}\n"
            f"    runs-on: ubuntu-latest\n"
        )
        (workflows_dir / f"ci-{area}.yml").write_text(content, encoding="utf-8")

    return tmp_path


def test_synthetic_valid_repo_passes(contract: Any, tmp_path: Path) -> None:
    root = _make_synthetic_repo(tmp_path)
    assert contract.check_contract(root) == []


def test_missing_pipeline_file_fails(contract: Any, tmp_path: Path) -> None:
    # Create a test in an area but omit its pipeline file
    root = _make_synthetic_repo(
        tmp_path,
        pipelines={
            "pdf": ("MAIW: PDF", "pdf-gate"),
            # odf pipeline deliberately missing
            "email": ("MAIW: Email", "email-gate"),
            "http": ("MAIW: HTTP", "http-gate"),
            "util": ("MAIW: Util", "util-gate"),
            "worker": ("MAIW: Worker", "worker-gate"),
            "packages": ("MAIW: Packages", "packages-gate"),
        },
    )
    errors = contract.check_contract(root)
    assert any("missing pipeline file" in e and "ci-odf.yml" in e for e in errors)


def test_forbidden_display_name_fails(contract: Any, tmp_path: Path) -> None:
    root = _make_synthetic_repo(
        tmp_path,
        pipelines={
            "pdf": ("Mistral Workflows: PDF", "pdf-gate"),  # forbidden prefix
            "odf": ("MAIW: ODF", "odf-gate"),
            "email": ("MAIW: Email", "email-gate"),
            "http": ("MAIW: HTTP", "http-gate"),
            "util": ("MAIW: Util", "util-gate"),
            "worker": ("MAIW: Worker", "worker-gate"),
            "packages": ("MAIW: Packages", "packages-gate"),
        },
    )
    errors = contract.check_contract(root)
    assert any("forbidden display name" in e for e in errors)


def test_wrong_display_name_fails(contract: Any, tmp_path: Path) -> None:
    root = _make_synthetic_repo(
        tmp_path,
        pipelines={
            "pdf": ("MAIW: Wrong", "pdf-gate"),  # wrong area name
            "odf": ("MAIW: ODF", "odf-gate"),
            "email": ("MAIW: Email", "email-gate"),
            "http": ("MAIW: HTTP", "http-gate"),
            "util": ("MAIW: Util", "util-gate"),
            "worker": ("MAIW: Worker", "worker-gate"),
            "packages": ("MAIW: Packages", "packages-gate"),
        },
    )
    errors = contract.check_contract(root)
    assert any("display name" in e and "!=" in e for e in errors)


def test_missing_gate_id_fails(contract: Any, tmp_path: Path) -> None:
    root = _make_synthetic_repo(
        tmp_path,
        pipelines={
            "pdf": ("MAIW: PDF", "wrong-gate"),  # wrong gate ID
            "odf": ("MAIW: ODF", "odf-gate"),
            "email": ("MAIW: Email", "email-gate"),
            "http": ("MAIW: HTTP", "http-gate"),
            "util": ("MAIW: Util", "util-gate"),
            "worker": ("MAIW: Worker", "worker-gate"),
            "packages": ("MAIW: Packages", "packages-gate"),
        },
    )
    errors = contract.check_contract(root)
    assert any("missing gate" in e and "pdf-gate" in e for e in errors)


def test_unknown_test_area_fails(contract: Any, tmp_path: Path) -> None:
    root = _make_synthetic_repo(
        tmp_path,
        test_areas={
            "pdf": ["test_pdf_example.py"],
            "unknown_area": ["test_unknown.py"],  # not in KNOWN_AREAS
        },
    )
    errors = contract.check_contract(root)
    assert any("unknown test area" in e for e in errors)


def test_test_outside_known_roots_fails(contract: Any, tmp_path: Path) -> None:
    root = _make_synthetic_repo(tmp_path)
    # Create a test file outside apps/worker/tests and packages/py
    stray = root / "stray" / "test_stray.py"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_text("# stray\n", encoding="utf-8")
    # The contract only scans apps/worker/tests and packages/py, so a stray
    # file there is not picked up. Instead, test the derivation function
    # directly with a file outside known roots.
    with pytest.raises(contract.ContractError):
        contract._derive_pipeline_for_test(root, stray)
