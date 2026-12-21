# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the repository-contract check."""

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
SCRIPT = REPO_ROOT / ".github/scripts/check_repo_contract.py"
QUALITY_REPORT_SCRIPT = REPO_ROOT / ".github/scripts/quality_report.py"


def _load_script(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def contract():
    return _load_script("check_repo_contract", SCRIPT)


def test_current_repository_satisfies_contract(contract):
    assert contract.contract_errors(REPO_ROOT) == []


def test_empty_root_reports_missing_files_templates_and_layout(contract, tmp_path):
    errors = contract.contract_errors(tmp_path)
    assert "missing required file: LICENSE" in errors
    assert "missing issue templates: .github/ISSUE_TEMPLATE/*.md" in errors
    assert "missing src layout: apps/worker/src/worker" in errors


def test_package_directories_without_markers_are_reported(contract, tmp_path):
    for project, package in contract.PYTHON_PACKAGES:
        (tmp_path / project / "src" / package).mkdir(parents=True)
    errors = contract.contract_errors(tmp_path)
    assert "missing py.typed marker: apps/worker/src/worker/py.typed" in errors
    assert "missing py.typed marker: packages/py/cli/src/cli/py.typed" in errors


def test_codeowners_needs_an_ownership_rule(contract, tmp_path):
    codeowners = tmp_path / ".github/CODEOWNERS"
    codeowners.parent.mkdir(parents=True)
    codeowners.write_text("# no ownership rules yet\n", encoding="utf-8")
    errors = contract.contract_errors(tmp_path)
    assert "CODEOWNERS has no ownership rules: .github/CODEOWNERS" in errors


def test_ci_and_quality_report_include_repo_contract():
    quality_report = _load_script("quality_report", QUALITY_REPORT_SCRIPT)
    assert any(
        section[0] == "REPO_CONTRACT" and section[2] == "repo-contract.log"
        for section in quality_report.SECTIONS
    )
    workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "- repo-contract" in workflow
    assert "REPO_CONTRACT: ${{ needs.repo-contract.result }}" in workflow


def test_pr_template_contains_future_review_gates():
    template = (REPO_ROOT / ".github/PULL_REQUEST_TEMPLATE.md").read_text(
        encoding="utf-8"
    )
    assert "CI is green for the exact head SHA" in template
    assert "Final diff reviewed after iterative fixes" in template
    assert "AI-generated code comments name the engine or LLM" in template


def test_agents_contains_review_conventions_without_duplicate_authorship_rule():
    agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "**AI-generated code comments**" in agents
    assert "**Final revision review:**" in agents
    assert "the human developer is the Author" not in agents


def test_architecture_decision_log_is_authoritative_and_mirrored():
    agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    architecture = (REPO_ROOT / "ARCHITECTURE.md").read_text(encoding="utf-8")
    german = (REPO_ROOT / "ARCHITECTURE.de.md").read_text(encoding="utf-8")
    assert "owner-approved project deviation from EG-DOC-05" in agents
    assert "## Architecture decision records" in architecture
    assert "## Architekturentscheidungen (ADRs)" in german
    assert "separate ADR files under `docs/` are deliberately not used" not in agents
