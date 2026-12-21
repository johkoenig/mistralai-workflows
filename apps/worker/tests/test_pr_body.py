# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for pull-request issue-reference enforcement."""

import importlib.util
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
SCRIPT = REPO_ROOT / ".github/scripts/check_pr_body.py"
QUALITY_REPORT_SCRIPT = REPO_ROOT / ".github/scripts/quality_report.py"


def _load_script(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def pr_body():
    return _load_script("check_pr_body", SCRIPT)


@pytest.mark.parametrize(
    "body",
    [
        "Refs #42",
        "Closes #42",
        "Fixes #42",
        "Resolves #42",
        "Related to #42",
        "Part of #42",
        "Refs [#42](https://github.com/example/project/issues/42)",
    ],
)
def test_issue_references_are_accepted(pr_body, body):
    assert pr_body.validate_body(body) == []


@pytest.mark.parametrize("body", ["", "No issue reference", "Refs issue 42"])
def test_missing_issue_reference_is_rejected(pr_body, body):
    assert pr_body.validate_body(body)


def test_comments_and_fenced_examples_do_not_count(pr_body):
    body = "<!-- Refs #42 -->\n```text\nCloses #42\n```"
    assert pr_body.validate_body(body)


@pytest.mark.parametrize(
    "body",
    [
        "Trivial fix exception: typo in documentation",
        "Trivial fix exception: repair a broken link",
    ],
)
def test_narrow_trivial_exceptions_are_accepted(pr_body, body):
    assert pr_body.validate_body(body) == []


@pytest.mark.parametrize(
    "body",
    [
        "Trivial fix exception:",
        "Trivial fix exception: dependency update",
        "Trivial fix exception: routine refactor",
    ],
)
def test_broad_or_empty_trivial_exceptions_are_rejected(pr_body, body):
    assert pr_body.validate_body(body)


def test_main_rejects_invalid_body_without_echoing_it(
    pr_body, tmp_path, monkeypatch, capsys
):
    event_path = tmp_path / "event.json"
    event_path.write_text(
        json.dumps({"pull_request": {"body": "sensitive raw marker"}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))

    assert pr_body.main() == 1
    assert "sensitive raw marker" not in capsys.readouterr().out


def test_main_skips_push_events(pr_body, monkeypatch):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    assert pr_body.main() == 0


def test_main_rejects_invalid_pull_request_payload(pr_body, tmp_path, monkeypatch):
    event_path = tmp_path / "event.json"
    event_path.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))
    assert pr_body.main() == 2


def test_ci_wires_pr_body_into_the_aggregate_gate(pr_body):
    workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    quality_report = _load_script("quality_report", QUALITY_REPORT_SCRIPT)

    assert (
        "types: [opened, reopened, ready_for_review, synchronize, edited]" in workflow
    )
    assert "  pr-body:\n    name: pr-body" in workflow
    assert "- pr-body" in workflow
    assert "PR_BODY: ${{ needs.pr-body.result }}" in workflow
    assert "python3 .github/scripts/check_pr_body.py" in workflow
    assert any(
        key == "PR_BODY" and log == "pr-body.log"
        for key, _title, log in quality_report.SECTIONS
    )


def test_aggregate_gate_rejects_pr_body_failure():
    quality_report = _load_script("quality_report", QUALITY_REPORT_SCRIPT)
    env = {key: "success" for key, _title, _log in quality_report.SECTIONS}
    env["PR_BODY"] = "failure"
    assert quality_report.unsuccessful_gates(env) == ["PR_BODY: failure"]


def test_pr_template_defines_linked_issue_and_acceptance_criteria():
    template = (REPO_ROOT / ".github/PULL_REQUEST_TEMPLATE.md").read_text(
        encoding="utf-8"
    )
    assert "## Linked issue" in template
    assert "## Acceptance criteria" in template


def test_issue_templates_define_acceptance_criteria():
    for name in ("bug_report.md", "feature_request.md"):
        template = (REPO_ROOT / ".github/ISSUE_TEMPLATE" / name).read_text(
            encoding="utf-8"
        )
        assert "## Acceptance criteria" in template


def test_release_automation_supplies_issue_references_and_acceptance():
    workflow = (REPO_ROOT / ".github/workflows/release-invoke.yml").read_text(
        encoding="utf-8"
    )
    assert workflow.count("Refs #95") == 2
    assert workflow.count("## Acceptance criteria") == 2
