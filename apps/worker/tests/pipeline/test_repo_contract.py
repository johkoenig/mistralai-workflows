# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the repository-contract check."""

import importlib.util
import io
import json
import os
import re
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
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


VALID_DEPENDABOT = """version: 2
updates:
  - package-ecosystem: "docker"
    directory: "/deploy/docker"
    schedule:
      interval: "weekly"
    groups:
      minor-patch:
        update-types: ["minor", "patch"]
"""

MISSING_GROUP_DEPENDABOT = """version: 2
updates:
  - package-ecosystem: "docker"
    directory: "/deploy/docker"
    schedule:
      interval: "weekly"
"""

MISSING_SCHEDULE_DEPENDABOT = """version: 2
updates:
  - package-ecosystem: "docker"
    directory: "/deploy/docker"
    groups:
      minor-patch:
        update-types: ["minor", "patch"]
"""

MONTHLY_SCHEDULE_DEPENDABOT = """version: 2
updates:
  - package-ecosystem: "docker"
    directory: "/deploy/docker"
    schedule:
      interval: "monthly"
    groups:
      minor-patch:
        update-types: ["minor", "patch"]
"""

GROUPED_MAJORS_DEPENDABOT = """version: 2
updates:
  - package-ecosystem: "docker"
    directory: "/deploy/docker"
    schedule:
      interval: "weekly"
    groups:
      minor-patch:
        update-types: ["minor", "patch", "major"]
"""

UNGROUPED_TYPES_DEPENDABOT = """version: 2
updates:
  - package-ecosystem: "docker"
    directory: "/deploy/docker"
    schedule:
      interval: "weekly"
    groups:
      all-updates:
"""

BLOCK_SEQUENCE_DEPENDABOT = """version: 2
updates:
  - package-ecosystem: "docker"
    directory: "/deploy/docker"
    schedule:
      interval: "weekly"
    groups:
      minor-patch:
        update-types:
          - "minor"
          - "patch"
"""


def _write_dependabot(root: Path, text: str) -> None:
    """Write a synthetic dependabot.yml into a temporary repository root.

    Args:
        root (Path): Temporary repository root.
        text (str): dependabot.yml content to write.
    """
    path = root / ".github" / "dependabot.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_dependabot_current_config_satisfies_eg_sec31(contract: Any) -> None:
    """Positive fixture (DB-01): the repository config passes the new check."""
    assert contract.dependabot_errors(REPO_ROOT) == []


def test_dependabot_valid_fixture_passes(contract: Any, tmp_path: Path) -> None:
    """Positive synthetic fixture: weekly schedule plus a minor-patch group."""
    _write_dependabot(tmp_path, VALID_DEPENDABOT)
    assert contract.dependabot_errors(tmp_path) == []


def test_dependabot_block_sequence_update_types_pass(
    contract: Any, tmp_path: Path
) -> None:
    """A block-sequence update-types list covers minor and patch as well."""
    _write_dependabot(tmp_path, BLOCK_SEQUENCE_DEPENDABOT)
    assert contract.dependabot_errors(tmp_path) == []


def test_dependabot_missing_group_fails(contract: Any, tmp_path: Path) -> None:
    """Negative fixture (DB-02): no group covers minor and patch updates."""
    _write_dependabot(tmp_path, MISSING_GROUP_DEPENDABOT)
    errors = contract.dependabot_errors(tmp_path)
    assert any("no group covers minor and patch updates" in error for error in errors)


def test_dependabot_missing_schedule_interval_fails(
    contract: Any, tmp_path: Path
) -> None:
    """Negative fixture (DB-02): an entry without a schedule interval."""
    _write_dependabot(tmp_path, MISSING_SCHEDULE_DEPENDABOT)
    errors = contract.dependabot_errors(tmp_path)
    assert any("missing schedule interval" in error for error in errors)


def test_dependabot_too_long_schedule_interval_fails(
    contract: Any, tmp_path: Path
) -> None:
    """Negative fixture (DB-02): an interval less frequent than weekly."""
    _write_dependabot(tmp_path, MONTHLY_SCHEDULE_DEPENDABOT)
    errors = contract.dependabot_errors(tmp_path)
    assert any("less frequent than weekly" in error for error in errors)


def test_dependabot_grouped_majors_fail(contract: Any, tmp_path: Path) -> None:
    """Negative fixture (DB-02): a group whose update-types include major."""
    _write_dependabot(tmp_path, GROUPED_MAJORS_DEPENDABOT)
    errors = contract.dependabot_errors(tmp_path)
    assert any("groups major updates" in error for error in errors)


def test_dependabot_group_without_update_types_groups_majors(
    contract: Any, tmp_path: Path
) -> None:
    """Negative fixture (DB-02): a group without update-types includes majors."""
    _write_dependabot(tmp_path, UNGROUPED_TYPES_DEPENDABOT)
    errors = contract.dependabot_errors(tmp_path)
    assert any("groups major updates" in error for error in errors)


def test_contract_errors_include_dependabot_violations(
    contract: Any, tmp_path: Path
) -> None:
    """The dependabot validation is wired into the main contract entry point."""
    _write_dependabot(tmp_path, MISSING_GROUP_DEPENDABOT)
    errors = contract.contract_errors(tmp_path)
    assert any("no group covers minor and patch updates" in error for error in errors)


def test_repo_contract_gate_covers_dependabot_grouping_in_ci() -> None:
    """DB-02: the repo-contract job runs the Dependabot grouping check."""
    workflow = (REPO_ROOT / ".github/workflows/eg-pipeline.yml").read_text(encoding="utf-8")
    match = re.search(
        r"^  repo-contract:\n(.*?)(?=^  [a-z])",
        workflow,
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None
    block = match.group(1)
    assert "python3 .github/scripts/check_repo_contract.py" in block


def test_eg_includes_repo_contract_as_its_own_gate_job() -> None:
    workflow = (REPO_ROOT / ".github/workflows/eg-pipeline.yml").read_text(encoding="utf-8")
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


def test_agents_contains_no_agent_howto_work_directives() -> None:
    agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "**Final revision review:**" not in agents
    assert "human developer as Author" not in agents
    assert "AI-assisted commits" not in agents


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


CI_AREA_WORKFLOWS = (
    ("ci-pdf.yml", "pdf-gate"),
    ("ci-odf.yml", "odf-gate"),
    ("ci-email.yml", "email-gate"),
    ("ci-http.yml", "http-gate"),
    ("ci-util.yml", "util-gate"),
    ("ci-worker.yml", "worker-gate"),
    ("ci-packages.yml", "packages-gate"),
    ("ci-deployment.yml", "deployment-gate"),
)


def test_ci_gate_is_single_job_workflow_with_api_polling() -> None:
    """ci.yml holds only the ci-gate aggregate, which polls area gates via API.

    The productive pipeline is split into area-specific workflows (issue
    #325). Because GitHub Actions `needs:` cannot cross workflow files, the
    required `ci-gate` aggregate polls the check-runs API for the area
    aggregate check runs. The job `name: ci-gate` must stay unchanged so the
    main ruleset context remains valid.
    """
    workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    jobs_section = workflow.split("\njobs:\n", 1)[1]
    job_ids = set(re.findall(r"^  ([a-z][a-z0-9-]*):$", jobs_section, re.MULTILINE))
    assert job_ids == {"ci-gate"}, f"ci.yml must contain only ci-gate, found {job_ids}"
    assert "name: ci-gate" in workflow, (
        "ci-gate job name must stay unchanged (main ruleset required-check context)"
    )
    assert "check_ci_gate.py" in workflow, (
        "ci-gate must poll area gates via .github/workflows/tools/check_ci_gate.py"
    )
    assert "actions: read" in workflow, (
        "ci-gate needs actions: read permission for the check-runs API"
    )
    assert 'name: "Mistral Workflows: CI"' in workflow, (
        "workflow display name must be product-specific, not the generic 'CI'"
    )


def test_ci_area_workflows_have_single_aggregate_covering_every_job() -> None:
    """Each area workflow carries exactly one aggregate covering all its jobs."""
    for workflow_name, aggregate_id in CI_AREA_WORKFLOWS:
        _assert_aggregate_covers_every_job(workflow_name, aggregate_id)


def test_ci_area_workflows_have_product_specific_names() -> None:
    """Every productive workflow display name is distinguishable from EG/metadata."""
    expected_names = {
        "ci.yml": "Mistral Workflows: CI",
        "ci-pdf.yml": "MAIW: PDF",
        "ci-odf.yml": "MAIW: ODF",
        "ci-email.yml": "MAIW: Email",
        "ci-http.yml": "MAIW: HTTP",
        "ci-util.yml": "MAIW: Util",
        "ci-worker.yml": "MAIW: Worker",
        "ci-packages.yml": "MAIW: Packages",
        "ci-deployment.yml": "Mistral Workflows: Deployment",
    }
    for workflow_name, expected in expected_names.items():
        workflow = (REPO_ROOT / ".github/workflows" / workflow_name).read_text(
            encoding="utf-8"
        )
        assert f'name: "{expected}"' in workflow, (
            f"{workflow_name} must have display name {expected!r}"
        )


def test_productive_workflows_ignore_pull_request_body_edits() -> None:
    """Body edits must not cancel and restart the productive CI runs.

    The productive workflows intentionally omit the ``edited`` pull-request
    event. A PR-body update must not create a second run for the same head SHA
    while the first run is still active, because the aggregate gate could then
    observe cancelled area gates from the superseded run.
    """
    for workflow_name in ("ci.yml", *(name for name, _ in CI_AREA_WORKFLOWS)):
        workflow = (REPO_ROOT / ".github/workflows" / workflow_name).read_text(
            encoding="utf-8"
        )
        assert "types: [opened, reopened, ready_for_review, synchronize]" in workflow, (
            f"{workflow_name} must not trigger on pull request body edits"
        )


def test_every_productive_check_covered_exactly_once() -> None:
    """Each pre-split ci.yml job lives in exactly one area workflow."""
    expected_jobs = {
        "ci-pdf.yml": {"test-pdf"},
        "ci-odf.yml": {"test-odf"},
        "ci-email.yml": {"test-email"},
        "ci-http.yml": {"test-http", "http-protocol"},
        "ci-util.yml": {"test-util"},
        "ci-worker.yml": {"test-worker-unit", "test-worker-integration"},
        "ci-packages.yml": {"test-cli", "test-utils", "test-env"},
        "ci-deployment.yml": {"docker", "skill-drift"},
    }
    seen: dict[str, str] = {}
    for workflow_name, expected in expected_jobs.items():
        workflow = (REPO_ROOT / ".github/workflows" / workflow_name).read_text(
            encoding="utf-8"
        )
        jobs_section = workflow.split("\njobs:\n", 1)[1]
        job_ids = set(re.findall(r"^  ([a-z][a-z0-9-]*):$", jobs_section, re.MULTILINE))
        # Subtract the aggregate job id; what remains are the check jobs.
        aggregate_id = dict(CI_AREA_WORKFLOWS)[workflow_name]
        check_jobs = job_ids - {aggregate_id}
        assert check_jobs == expected, (
            f"{workflow_name} check jobs {check_jobs} != expected {expected}"
        )
        for job in check_jobs:
            assert job not in seen, (
                f"job {job} covered in both {seen[job]} and {workflow_name}"
            )
            seen[job] = workflow_name
    assert set(seen) == {
        "test-pdf",
        "test-odf",
        "test-email",
        "test-http",
        "http-protocol",
        "test-util",
        "test-worker-unit",
        "test-worker-integration",
        "test-cli",
        "test-utils",
        "test-env",
        "docker",
        "skill-drift",
    }


def test_check_ci_gate_script_exists_and_has_expected_gates() -> None:
    """The ci-gate polling script declares exactly the eight area gate names."""
    script = REPO_ROOT / ".github/workflows/tools/check_ci_gate.py"
    assert script.is_file(), "check_ci_gate.py must exist"
    module = _load_script("check_ci_gate", script)
    assert module.EXPECTED_GATES == frozenset(
        {
            "pdf-gate",
            "odf-gate",
            "email-gate",
            "http-gate",
            "util-gate",
            "worker-gate",
            "packages-gate",
            "deployment-gate",
        }
    ), "EXPECTED_GATES must match the eight area aggregate job names"


def test_check_ci_gate_negative_control_missing_gate_detected() -> None:
    """A check-runs response missing one area gate must be detected as missing.

    Negative control (issue #325 AC-02): the ci-gate aggregate must fail when
    a required area gate is absent from the check-runs API response.
    """
    script = REPO_ROOT / ".github/workflows/tools/check_ci_gate.py"
    module = _load_script("check_ci_gate", script)

    # Simulate an API response that only contains seven of the eight gates.
    fake_response = {
        "check_runs": [
            {
                "name": "pdf-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "odf-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "email-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "http-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "util-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "worker-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "packages-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            # deployment-gate is missing entirely
        ]
    }
    original_gh_api = module._gh_api
    try:
        module._gh_api = lambda endpoint: fake_response
        statuses = module._latest_gate_statuses("abc123", "owner/repo")
    finally:
        module._gh_api = original_gh_api
    missing = module.EXPECTED_GATES - set(statuses)
    assert missing == {"deployment-gate"}, (
        f"missing gates should be {{'deployment-gate'}}, got {missing}"
    )


def test_check_ci_gate_negative_control_failed_gate_detected() -> None:
    """A check-runs response with a failed area gate must be detected as failed.

    Negative control (issue #325 AC-02): the ci-gate aggregate must fail when
    a required area gate reports a non-success conclusion.
    """
    script = REPO_ROOT / ".github/workflows/tools/check_ci_gate.py"
    module = _load_script("check_ci_gate", script)

    fake_response = {
        "check_runs": [
            {
                "name": "pdf-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "odf-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "email-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "http-gate",
                "status": "completed",
                "conclusion": "failure",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "util-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "worker-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "packages-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
            {
                "name": "deployment-gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-27T12:00:00Z",
            },
        ]
    }
    original_gh_api = module._gh_api
    try:
        module._gh_api = lambda endpoint: fake_response
        statuses = module._latest_gate_statuses("abc123", "owner/repo")
    finally:
        module._gh_api = original_gh_api
    failed = {
        k: v
        for k, v in statuses.items()
        if v not in (module.GREEN_CONCLUSION, module.PENDING_RESULT)
    }
    assert failed == {"http-gate": "failure"}, (
        f"failed gates should be {{'http-gate': 'failure'}}, got {failed}"
    )


def _area_gate_block(workflow_name: str, aggregate_id: str) -> str:
    """Return the aggregate job block of one area workflow (issue #333 helpers).

    Args:
        workflow_name (str): Workflow file name under .github/workflows.
        aggregate_id (str): Job ID of the area aggregate gate.

    Returns:
        str: The gate job block below the job ID line.
    """
    workflow = (REPO_ROOT / ".github/workflows" / workflow_name).read_text(encoding="utf-8")
    jobs_section = workflow.split("\njobs:\n", 1)[1]
    match = re.search(
        rf"^  {aggregate_id}:\n(.*?)(?=^  [a-z])",
        jobs_section,
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None, f"{workflow_name}: aggregate block not found"
    return match.group(1)


def _gate_needs_ids(workflow_name: str, aggregate_id: str) -> list[str]:
    """Return the job IDs one area gate declares in its needs list.

    Args:
        workflow_name (str): Workflow file name under .github/workflows.
        aggregate_id (str): Job ID of the area aggregate gate.

    Returns:
        list[str]: Needed job IDs in declaration order.
    """
    block = _area_gate_block(workflow_name, aggregate_id)
    needs_match = re.search(r"needs: \[([^\]]*)\]", block)
    assert needs_match is not None, f"{workflow_name}: needs list not found"
    return [item.strip() for item in needs_match.group(1).split(",")]


def _run_aggregate_gate(needs: dict[str, str], event_name: str) -> tuple[int, str]:
    """Run the shared aggregate gate tool's main() with a synthetic needs context.

    Args:
        needs (dict[str, str]): Job ID to result pairs for NEEDS_JSON.
        event_name (str): GitHub event name for EVENT_NAME.

    Returns:
        tuple[int, str]: Exit code and captured standard output.
    """
    module = _load_script(
        "check_aggregate_gate", REPO_ROOT / ".github/workflows/tools/check_aggregate_gate.py"
    )
    environment = {
        "EVENT_NAME": event_name,
        "NEEDS_JSON": json.dumps(
            {job_id: {"result": result} for job_id, result in needs.items()}
        ),
        "PR_ONLY_JOB_IDS": "",
    }
    output = io.StringIO()
    with mock.patch.dict(os.environ, environment, clear=True), redirect_stdout(output):
        exit_code: int = module.main()
    return exit_code, output.getvalue()


def _check_run(name: str, conclusion: str) -> dict[str, Any]:
    """Build one synthetic completed check-run entry for the ci-gate fixtures.

    Args:
        name (str): Check-run name (an area gate name).
        conclusion (str): Check-run conclusion.

    Returns:
        dict[str, Any]: Synthetic check-run entry.
    """
    return {
        "name": name,
        "status": "completed",
        "conclusion": conclusion,
        "started_at": "2026-12-27T12:00:00Z",
    }


def _all_green_check_runs() -> list[dict[str, Any]]:
    """Build the all-green synthetic check-run fixture for the eight area gates.

    Returns:
        list[dict[str, Any]]: One successful check run per area gate.
    """
    return [
        _check_run("pdf-gate", "success"),
        _check_run("odf-gate", "success"),
        _check_run("email-gate", "success"),
        _check_run("http-gate", "success"),
        _check_run("util-gate", "success"),
        _check_run("worker-gate", "success"),
        _check_run("packages-gate", "success"),
        _check_run("deployment-gate", "success"),
    ]


def _run_ci_gate(check_runs: list[dict[str, Any]]) -> tuple[int, str]:
    """Run check_ci_gate.main() against a synthetic check-runs response.

    Only immediate paths are exercised (all green or a non-green conclusion);
    missing or pending gates would poll until the timeout.

    Args:
        check_runs (list[dict[str, Any]]): Synthetic check-run entries.

    Returns:
        tuple[int, str]: Exit code and captured standard output.
    """
    script = REPO_ROOT / ".github/workflows/tools/check_ci_gate.py"
    module = _load_script("check_ci_gate", script)
    fake_response = {"check_runs": check_runs}
    original_gh_api = module._gh_api
    module._gh_api = lambda endpoint: fake_response
    environment = {
        "TARGET_SHA": "abc123",
        "GITHUB_REPOSITORY": "owner/repo",
        "GH_TOKEN": "synthetic-token",
    }
    output = io.StringIO()
    try:
        with mock.patch.dict(os.environ, environment, clear=True), redirect_stdout(output):
            exit_code: int = module.main()
    finally:
        module._gh_api = original_gh_api
    return exit_code, output.getvalue()


def test_ci_area_gates_use_shared_event_aware_gate_tool() -> None:
    """AG-02 (issue #333): no inline aggregate copies remain in the area workflows.

    Every area gate invokes the shared check_aggregate_gate.py with NEEDS_JSON,
    EVENT_NAME and an empty PR_ONLY_JOB_IDS allowlist, and checks out the
    repository because the aggregate executes a repository tool.
    """
    for workflow_name, aggregate_id in CI_AREA_WORKFLOWS:
        block = _area_gate_block(workflow_name, aggregate_id)
        assert (
            "run: python3 .github/workflows/tools/check_aggregate_gate.py" in block
        ), workflow_name
        assert "NEEDS_JSON: ${{ toJSON(needs) }}" in block, workflow_name
        assert "EVENT_NAME: ${{ github.event_name }}" in block, workflow_name
        assert 'PR_ONLY_JOB_IDS: ""' in block, workflow_name
        assert "actions/checkout@" in block, workflow_name
        assert "persist-credentials: false" in block, workflow_name
        assert "python3 -c" not in block, workflow_name
        workflow = (REPO_ROOT / ".github/workflows" / workflow_name).read_text(
            encoding="utf-8"
        )
        assert "Skipped jobs (tolerated)" not in workflow, workflow_name


def test_ci_area_gates_fail_closed_on_skipped_needs() -> None:
    """AG-01 negative control (issue #333): skipped-only needs fail every area gate.

    Each area gate evaluates its own declared needs through the shared tool:
    skipped-only needs exit non-zero on pull_request and on push (empty
    allowlist); success-only needs exit 0 on both events.
    """
    for workflow_name, aggregate_id in CI_AREA_WORKFLOWS:
        job_ids = _gate_needs_ids(workflow_name, aggregate_id)
        assert job_ids, f"{workflow_name}: gate needs list is empty"
        skipped_only = {job_id: "skipped" for job_id in job_ids}
        success_only = {job_id: "success" for job_id in job_ids}
        for event_name in ("pull_request", "push"):
            exit_code, _ = _run_aggregate_gate(skipped_only, event_name)
            assert exit_code != 0, (
                f"{aggregate_id} tolerated skipped needs on {event_name}"
            )
            exit_code, _ = _run_aggregate_gate(success_only, event_name)
            assert exit_code == 0, (
                f"{aggregate_id} rejected success-only needs on {event_name}"
            )


def test_ci_area_gates_fail_closed_on_non_green_needs() -> None:
    """AG-01 negative controls (issue #333): further non-green needs fail every gate.

    failed, cancelled and timed_out needs exit non-zero on pull_request, and a
    needs entry without a result field is a configuration error (exit 2).
    """
    for workflow_name, aggregate_id in CI_AREA_WORKFLOWS:
        job_ids = _gate_needs_ids(workflow_name, aggregate_id)
        for result in ("failure", "cancelled", "timed_out"):
            needs = {job_id: "success" for job_id in job_ids}
            needs[job_ids[0]] = result
            exit_code, _ = _run_aggregate_gate(needs, "pull_request")
            assert exit_code != 0, (
                f"{aggregate_id} tolerated {result} on pull_request"
            )
        module = _load_script(
            "check_aggregate_gate",
            REPO_ROOT / ".github/workflows/tools/check_aggregate_gate.py",
        )
        environment = {
            "EVENT_NAME": "pull_request",
            "NEEDS_JSON": json.dumps({job_ids[0]: {}}),
            "PR_ONLY_JOB_IDS": "",
        }
        with mock.patch.dict(os.environ, environment, clear=True), redirect_stdout(
            io.StringIO()
        ):
            exit_code = module.main()
        assert exit_code != 0, (
            f"{aggregate_id} accepted a needs entry without a result field"
        )


def test_check_ci_gate_negative_control_skipped_gate_fails() -> None:
    """AG-03 negative control (issue #333): a skipped area gate fails ci-gate.

    Synthetic check-run fixture: three area gates green, one concluded
    `skipped` — main() must exit non-zero and name the skipped gate.
    """
    runs = _all_green_check_runs()
    runs[3] = _check_run("http-gate", "skipped")
    exit_code, output = _run_ci_gate(runs)
    assert exit_code == 1, f"ci-gate tolerated a skipped area gate: {output}"
    assert "http-gate=skipped" in output


def test_check_ci_gate_negative_control_non_green_conclusions_fail() -> None:
    """AG-03 negative controls (issue #333): every non-green conclusion fails ci-gate."""
    for conclusion in ("failure", "cancelled", "timed_out", "neutral", "action_required"):
        runs = _all_green_check_runs()
        runs[6] = _check_run("packages-gate", conclusion)
        exit_code, output = _run_ci_gate(runs)
        assert exit_code == 1, (
            f"ci-gate tolerated packages-gate={conclusion}: {output}"
        )
        assert f"packages-gate={conclusion}" in output


def test_check_ci_gate_all_green_exits_zero() -> None:
    """AG-03 positive control (issue #333): all-green area gates exit 0."""
    exit_code, output = _run_ci_gate(_all_green_check_runs())
    assert exit_code == 0, output
    assert "All area gates green" in output


def test_eg_pipeline_jobs_carry_rule_id_labels() -> None:
    workflow = (REPO_ROOT / ".github/workflows/eg-pipeline.yml").read_text(encoding="utf-8")
    jobs_section = workflow.split("\njobs:\n", 1)[1]
    names = [
        n.strip('"')
        for n in re.findall(r"^    name: (.+)$", jobs_section, re.MULTILINE)
    ]
    assert names[0] == "DEV-50: all checks are green before merge", (
        "aggregate adopts the EG 2.1.0 reference required-check name"
    )
    assert len(names) > 1
    rule_ids = []
    for name in names:
        match = re.match(r"^([A-Z]{3}-\d{2}|ADR-\d{4}):", name)
        if match:
            rule_ids.append(match.group(1))
        # Repo-specific jobs without an EG rule ID are allowed (e.g. tool-tests).
    assert len(rule_ids) == len(set(rule_ids)), (
        f"duplicate rule IDs in eg-pipeline.yml job names: {rule_ids}"
    )


def test_ci_exception_steps_carry_rule_id_labels() -> None:
    """Gate rule-ID labels live in the area workflows, not in ci.yml."""
    labels = ("(COD-51 gate)", "(coverage artifact)", "(SEC-20 gate)", "(SEC-32 gate)", "(COD-21 gate)")
    totals = {label: 0 for label in labels}
    for workflow_name, _ in CI_AREA_WORKFLOWS:
        workflow = (REPO_ROOT / ".github/workflows" / workflow_name).read_text(
            encoding="utf-8"
        )
        for label in labels:
            totals[label] += workflow.count(label)
    assert totals["(COD-51 gate)"] == 3  # 1 cli + 1 utils + 1 env in ci-packages.yml (worker area pipelines use coverage artifacts, floor check in #343)
    assert totals["(coverage artifact)"] == 11  # pdf/odf/email/http/worker: 2 each, util: 1 (unit only)
    assert totals["(SEC-20 gate)"] == 2  # hadolint + trivy config scan
    assert totals["(SEC-32 gate)"] == 1  # trivy image scan
    assert totals["(COD-21 gate)"] == 1  # docker base image compatibility


def test_workflow_files_parse_as_yaml() -> None:
    yaml = pytest.importorskip("yaml")
    for name in (
        "ci.yml",
        "ci-pdf.yml",
        "ci-odf.yml",
        "ci-email.yml",
        "ci-http.yml",
        "ci-util.yml",
        "ci-worker.yml",
        "ci-packages.yml",
        "ci-deployment.yml",
        "eg-pipeline.yml",
        "eg-pr-metadata.yml",
        "eg-issue-metadata.yaml",
    ):
        workflow = (REPO_ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
        data = yaml.safe_load(workflow)
        assert isinstance(data, dict) and isinstance(data.get("jobs"), dict), name


def test_eg_job_names_with_rule_ids_are_yaml_quoted() -> None:
    # Regression guard (issue #276 hotfix): a rule-ID label contains ": ",
    # which breaks YAML plain scalars — job names carrying one must be quoted.
    workflow = (REPO_ROOT / ".github/workflows/eg-pipeline.yml").read_text(encoding="utf-8")
    for line in workflow.splitlines():
        match = re.match(r"^    name: (.*)$", line)
        if not match:
            continue
        value = match.group(1)
        assert value.startswith('"') and value.endswith('"'), (
            f"unquoted job name (YAML colon hazard): {value}"
        )


def test_eg_has_single_aggregate_gate_covering_every_job() -> None:
    _assert_aggregate_covers_every_job("eg-pipeline.yml", "eg")


def test_metadata_has_single_aggregate_gate_covering_every_job() -> None:
    _assert_aggregate_covers_every_job("eg-pr-metadata.yml", "metadata")


def test_metadata_workflows_are_isolated_from_full_eg_events() -> None:
    eg_workflow = (REPO_ROOT / ".github/workflows/eg-pipeline.yml").read_text(encoding="utf-8")
    metadata_workflow = (REPO_ROOT / ".github/workflows/eg-pr-metadata.yml").read_text(
        encoding="utf-8"
    )
    issue_workflow = (REPO_ROOT / ".github/workflows/eg-issue-metadata.yaml").read_text(
        encoding="utf-8"
    )
    eg_events = eg_workflow.split("on:", 1)[1].split("concurrency:", 1)[0]
    assert "types: [opened, synchronize, reopened]" in eg_events
    assert "labeled" not in eg_events and "unlabeled" not in eg_events
    assert (
        "types: [opened, synchronize, reopened, labeled, unlabeled]"
        in metadata_workflow
    )
    assert (
        "group: eg-metadata-${{ github.event.pull_request.number }}"
        in metadata_workflow
    )
    assert "cancel-in-progress: false" in metadata_workflow
    assert (
        "types: [opened, edited, labeled, unlabeled, typed, untyped]" in issue_workflow
    )


def test_eg_aggregate_uses_event_aware_gate_without_legacy_metadata_jobs() -> None:
    workflow = (REPO_ROOT / ".github/workflows/eg-pipeline.yml").read_text(encoding="utf-8")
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
