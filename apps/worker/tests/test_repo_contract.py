# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the repository-contract check."""

import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
SCRIPT = REPO_ROOT / ".github/scripts/check_repo_contract.py"


def _load_script(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def contract() -> Any:
    return _load_script("check_repo_contract", SCRIPT)


def test_current_repository_satisfies_contract(contract: Any) -> None:
    assert contract.contract_errors(REPO_ROOT) == []


def test_empty_root_reports_missing_files_templates_and_layout(
    contract: Any, tmp_path: Path
) -> None:
    errors = contract.contract_errors(tmp_path)
    assert "missing required file: LICENSE" in errors
    assert "missing required file: README.md" in errors
    assert "missing required file: SECURITY.md" in errors
    assert "missing required file: AUTHORS.md" in errors
    assert "missing required file: THIRD-PARTY-LICENSES.md" in errors
    assert "missing issue templates: .github/ISSUE_TEMPLATE/*.md" in errors
    assert "missing src layout: apps/worker/src/worker" in errors


def test_package_directories_without_markers_are_reported(
    contract: Any, tmp_path: Path
) -> None:
    for project, package in contract.PYTHON_PACKAGES:
        (tmp_path / project / "src" / package).mkdir(parents=True)
    errors = contract.contract_errors(tmp_path)
    assert "missing py.typed marker: apps/worker/src/worker/py.typed" in errors
    assert "missing py.typed marker: packages/py/cli/src/cli/py.typed" in errors


def test_codeowners_needs_an_ownership_rule(contract: Any, tmp_path: Path) -> None:
    codeowners = tmp_path / ".github/CODEOWNERS"
    codeowners.parent.mkdir(parents=True)
    codeowners.write_text("# no ownership rules yet\n", encoding="utf-8")
    errors = contract.contract_errors(tmp_path)
    assert "CODEOWNERS has no ownership rules: .github/CODEOWNERS" in errors


def test_eg_includes_repo_contract_as_its_own_gate_job() -> None:
    workflow = (REPO_ROOT / ".github/workflows/eg.yml").read_text(encoding="utf-8")
    assert '  repo-contract:\n    name: "COD-11:' in workflow
    assert "python3 .github/scripts/check_repo_contract.py" in workflow
    assert "quality-report" not in workflow
    assert "quality_report" not in workflow


def test_pr_template_contains_future_review_gates() -> None:
    template = (REPO_ROOT / ".github/PULL_REQUEST_TEMPLATE.md").read_text(
        encoding="utf-8"
    )
    assert "Required CI run links" in template
    assert "Final diff reviewed after iterative fixes" in template
    assert "## AI disclosure" in template
    assert "durable preventive artifact" in template


def test_agents_contains_review_conventions_and_authorship_rule() -> None:
    agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "**Final revision review:**" in agents
    assert "human developer as Author" in agents


def test_architecture_decisions_live_in_docs_adr_as_madr_files() -> None:
    agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    architecture = (REPO_ROOT / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "EG-DOC-05" not in agents, (
        "stale EG-DOC-05 reference must be removed (EG-DOC-40)"
    )
    assert "docs/adr/" in agents
    assert "## Architecture decision records" in architecture
    assert "docs/adr/" in architecture
    adr_dir = REPO_ROOT / "docs/adr"
    adr_files = sorted(adr_dir.glob("*.md"))
    assert adr_files, (
        "docs/adr/ must carry MADR architecture decision records (EG-DOC-40)"
    )
    for adr in adr_files:
        text = adr.read_text(encoding="utf-8")
        assert "SPDX-License-Identifier" in text, f"{adr.name} needs an SPDX header"
        assert re.search(r"^- Status:", text, re.MULTILINE), (
            f"{adr.name} must follow the MADR template (Status line)"
        )
        assert re.search(r"^- Date:", text, re.MULTILINE), (
            f"{adr.name} must follow the MADR template (Date line)"
        )


DELETED_GERMAN_MIRRORS = (
    "ARCHITECTURE.de.md",
    "CHANGELOG.de.md",
    "OPERATIONS.de.md",
    "RELEASE.de.md",
    "TESTING.de.md",
)
RETAINED_GERMAN_DOCS = ("README.de.md", "WORKFLOWS.de.md")


def test_german_mirrors_contract() -> None:
    """Only README.de.md and WORKFLOWS.de.md remain as German documentation.

    The five non-user-facing German mirrors are deleted, the retained German
    docs reference no deleted file, and no current instruction or automation
    requires a deleted file (issue #326, AC-01 through AC-03). Changelog
    history may name removed files, so CHANGELOG.md and this contract test
    itself are excluded from the reference scan.
    """
    for name in DELETED_GERMAN_MIRRORS:
        assert not (REPO_ROOT / name).exists(), f"{name} must be deleted"
    for name in RETAINED_GERMAN_DOCS:
        assert (REPO_ROOT / name).is_file(), f"{name} must be retained"
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        for deleted in DELETED_GERMAN_MIRRORS:
            assert deleted not in text, f"{name} references deleted {deleted}"
    excluded_dirs = {".git", "node_modules", ".agents"}
    excluded_files = {"CHANGELOG.md", "test_repo_contract.py"}
    for path in REPO_ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in excluded_dirs for part in path.parts):
            continue
        if path.name in excluded_files:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary fixture
        for name in DELETED_GERMAN_MIRRORS:
            assert name not in text, (
                f"{path.relative_to(REPO_ROOT)} references deleted {name}"
            )


def test_markdownlint_config_requires_sequential_ordered_lists() -> None:
    config = (REPO_ROOT / ".markdownlint.yaml").read_text(encoding="utf-8")
    assert re.search(r"MD029:\s*\n\s*style: ordered", config)


def test_issue_templates_carry_frontmatter_with_name_labels_and_type() -> None:
    templates = sorted((REPO_ROOT / ".github/ISSUE_TEMPLATE").glob("*.md"))
    assert templates, "no issue templates found"
    for template in templates:
        lines = template.read_text(encoding="utf-8").splitlines()
        assert lines[0] == "---", f"{template.name} lacks frontmatter"
        end = lines.index("---", 1)
        frontmatter = "\n".join(lines[1:end])
        assert re.search(r"^name: .+", frontmatter, re.MULTILINE), template.name
        assert re.search(r"^labels: \[.+\]", frontmatter, re.MULTILINE), template.name
        assert re.search(r"^type: (Bug|Feature|Task)$", frontmatter, re.MULTILINE), (
            template.name
        )


def _assert_aggregate_covers_every_job(workflow_name: str, aggregate_id: str) -> None:
    workflow = (REPO_ROOT / ".github/workflows" / workflow_name).read_text(
        encoding="utf-8"
    )
    jobs_section = workflow.split("\njobs:\n", 1)[1]
    job_ids = set(re.findall(r"^  ([a-z][a-z0-9-]*):$", jobs_section, re.MULTILINE))
    assert aggregate_id in job_ids
    match = re.search(
        rf"^  {aggregate_id}:\n(.*?)(?=^  [a-z])",
        jobs_section,
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None
    block = match.group(1)
    assert "if: always()" in block
    needs_match = re.search(r"needs: \[([^\]]*)\]", block)
    assert needs_match is not None
    needed = {item.strip() for item in needs_match.group(1).split(",")}
    assert needed == job_ids - {aggregate_id}


def test_ci_has_single_aggregate_gate_covering_every_job() -> None:
    _assert_aggregate_covers_every_job("ci.yml", "ci-gate")


def test_eg_pipeline_jobs_carry_rule_id_labels() -> None:
    workflow = (REPO_ROOT / ".github/workflows/eg.yml").read_text(encoding="utf-8")
    jobs_section = workflow.split("\njobs:\n", 1)[1]
    names = [
        n.strip('"')
        for n in re.findall(r"^    name: (.+)$", jobs_section, re.MULTILINE)
    ]
    assert names[0] == "DEV-50: all checks are green before merge", (
        "aggregate adopts the EG 2.1.0 reference required-check name"
    )
    assert len(names) > 1
    for name in names:
        assert re.match(r"^([A-Z]{3}-\d{2}|ADR-\d{4}):", name), name


def test_ci_exception_steps_carry_rule_id_labels() -> None:
    workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert workflow.count("(COD-51 gate)") == 4
    assert workflow.count("(SEC-20 gate)") == 2
    assert workflow.count("(SEC-32 gate)") == 1
    assert workflow.count("(COD-21 gate)") == 1


def test_workflow_files_parse_as_yaml() -> None:
    yaml = pytest.importorskip("yaml")
    for name in ("ci.yml", "eg.yml", "eg-pr-metadata.yml", "eg-issue-metadata.yaml"):
        workflow = (REPO_ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
        data = yaml.safe_load(workflow)
        assert isinstance(data, dict) and isinstance(data.get("jobs"), dict), name


def test_eg_job_names_with_rule_ids_are_yaml_quoted() -> None:
    # Regression guard (issue #276 hotfix): a rule-ID label contains ": ",
    # which breaks YAML plain scalars — job names carrying one must be quoted.
    workflow = (REPO_ROOT / ".github/workflows/eg.yml").read_text(encoding="utf-8")
    for line in workflow.splitlines():
        match = re.match(r"^    name: (.*)$", line)
        if not match:
            continue
        value = match.group(1)
        assert value.startswith('"') and value.endswith('"'), (
            f"unquoted job name (YAML colon hazard): {value}"
        )


def test_eg_has_single_aggregate_gate_covering_every_job() -> None:
    _assert_aggregate_covers_every_job("eg.yml", "eg")


def test_metadata_has_single_aggregate_gate_covering_every_job() -> None:
    _assert_aggregate_covers_every_job("eg-pr-metadata.yml", "metadata")


def test_metadata_workflows_are_isolated_from_full_eg_events() -> None:
    eg_workflow = (REPO_ROOT / ".github/workflows/eg.yml").read_text(encoding="utf-8")
    metadata_workflow = (REPO_ROOT / ".github/workflows/eg-pr-metadata.yml").read_text(
        encoding="utf-8"
    )
    issue_workflow = (REPO_ROOT / ".github/workflows/eg-issue-metadata.yaml").read_text(
        encoding="utf-8"
    )
    eg_events = eg_workflow.split("on:", 1)[1].split("concurrency:", 1)[0]
    assert "types: [opened, synchronize, reopened]" in eg_events
    assert "labeled" not in eg_events and "unlabeled" not in eg_events
    assert "types: [opened, synchronize, reopened, labeled, unlabeled]" in metadata_workflow
    assert "group: eg-metadata-${{ github.event.pull_request.number }}" in metadata_workflow
    assert "cancel-in-progress: false" in metadata_workflow
    assert "types: [opened, edited, labeled, unlabeled, typed, untyped]" in issue_workflow


def test_eg_aggregate_uses_event_aware_gate_without_legacy_metadata_jobs() -> None:
    workflow = (REPO_ROOT / ".github/workflows/eg.yml").read_text(encoding="utf-8")
    assert "EVENT_NAME: ${{ github.event_name }}" in workflow
    assert 'PR_ONLY_JOB_IDS: ""' in workflow
    assert "run: python3 .github/workflows/tools/check_aggregate_gate.py" in workflow
    assert "pr-body" not in workflow
    assert "issue-metadata" not in workflow
    assert "check_issue_metadata.py" not in workflow
    assert "continue-on-error: true" not in workflow


def test_metadata_gate_has_exact_required_check_name() -> None:
    workflow = (REPO_ROOT / ".github/workflows/eg-pr-metadata.yml").read_text(
        encoding="utf-8"
    )
    assert 'name: "DEV-50: metadata checks are green before merge"' in workflow
    assert "needs: [pr-metadata, pr-issue-ref]" in workflow
    assert "run: python3 .github/workflows/tools/check_item_metadata.py" in workflow
    assert "run: python3 .github/workflows/tools/check_pr_issue_ref.py" in workflow


def test_ble001_enforced_repo_wide_with_documented_exceptions() -> None:
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    global_ignore = re.search(r"^ignore = \[(.*)\]$", pyproject, re.MULTILINE)
    assert global_ignore is not None, "global ruff ignore list missing"
    assert "BLE001" not in global_ignore.group(1), (
        "BLE001 must not be ignored globally (EG-COD-40 strict interpretation)"
    )
    extend_select = re.search(r"^extend-select = \[(.*)\]$", pyproject, re.MULTILINE)
    assert extend_select is not None, "global ruff extend-select list missing"
    for rule in ("BLE001", "S110", "S112"):
        assert f'"{rule}"' in extend_select.group(1), (
            f"{rule} must be selected repo-wide (EG-COD-40 strict interpretation)"
        )
    assert '"apps/worker/src/worker/workflows/**" = ["BLE001"]' not in pyproject, (
        "the workflows-package BLE001 per-file-ignore must be removed (owner decision 2026-12-26)"
    )
    workflows_dir = REPO_ROOT / "apps/worker/src/worker/workflows"
    noqa_count = sum(
        path.read_text(encoding="utf-8").count("# noqa: BLE001")
        for path in workflows_dir.rglob("*.py")
    )
    assert noqa_count == 23, (
        f"expected exactly 23 documented BLE001 trust-boundary exceptions, found {noqa_count}"
    )


def test_ble001_negative_control_undocumented_broad_catch_fails() -> None:
    """A synthetic undocumented broad catch must fail the ruff BLE001 scan (EXC-01)."""
    import shutil
    import tempfile

    ruff_bin = shutil.which("ruff")
    if ruff_bin is None:
        pytest.skip("ruff binary not available in PATH")

    with tempfile.TemporaryDirectory() as tmpdir:
        bad_file = Path(tmpdir) / "bad_catch.py"
        bad_file.write_text(
            "def f():\n    try:\n        pass\n    except Exception:\n        pass\n",
            encoding="utf-8",
        )
        result = subprocess.run(
            [ruff_bin, "check", "--select", "BLE001", "--no-cache", str(bad_file)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode != 0, (
            "ruff BLE001 must flag an undocumented broad catch (negative control)"
        )
        assert "BLE001" in result.stdout, result.stdout


def test_cod31_productive_check_passes_with_documented_allowlist() -> None:
    script = REPO_ROOT / ".github/scripts/check_return_types_productive.py"
    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
