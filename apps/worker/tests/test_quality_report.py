# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for aggregate CI quality-gate enforcement."""

import importlib.util
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
SCRIPT = REPO_ROOT / ".github/scripts/quality_report.py"


def _load_quality_report():
    spec = importlib.util.spec_from_file_location("quality_report", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def quality_report():
    return _load_quality_report()


def _successful_env(quality_report):
    return {key: "success" for key, _title, _log in quality_report.SECTIONS}


def test_all_successful_gates_pass(quality_report):
    assert quality_report.unsuccessful_gates(_successful_env(quality_report)) == []


def test_unsuccessful_and_missing_gates_are_reported_once(quality_report):
    env = _successful_env(quality_report)
    env["DEPENDENCIES"] = "failure"
    env["REPO_CONTRACT"] = "skipped"
    env["LINT"] = "cancelled"
    del env["MARKDOWN_LINT"]
    env["HTTP_PROTOCOL"] = "failure"

    assert quality_report.unsuccessful_gates(env) == [
        "DEPENDENCIES: failure",
        "REPO_CONTRACT: skipped",
        "LINT: cancelled",
        "MARKDOWN_LINT: missing",
        "HTTP_PROTOCOL: failure",
    ]


def test_check_mode_fails_without_publishing(quality_report, monkeypatch):
    env = _successful_env(quality_report)
    env["DEPENDENCIES"] = "failure"
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sys, "argv", ["quality_report.py", "--check-gates"])

    def unexpected_publish():
        raise AssertionError("publishing must not run in check mode")

    monkeypatch.setattr(quality_report, "build_report", unexpected_publish)
    with pytest.raises(SystemExit, match="DEPENDENCIES: failure"):
        quality_report.main()


def test_check_mode_succeeds_without_publishing(quality_report, monkeypatch):
    for key, value in _successful_env(quality_report).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sys, "argv", ["quality_report.py", "--check-gates"])

    def unexpected_publish():
        raise AssertionError("publishing must not run in check mode")

    monkeypatch.setattr(quality_report, "build_report", unexpected_publish)
    quality_report.main()


def test_workflow_contains_negative_control_and_final_gate(quality_report):
    workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert (
        "if DEPENDENCIES=failure python3 .github/scripts/quality_report.py --check-gates"
        in workflow
    )
    assert (
        workflow.count("run: python3 .github/scripts/quality_report.py --check-gates")
        == 1
    )
