# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for branch-name convention enforcement."""

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
SCRIPT = REPO_ROOT / ".github/scripts/check_branch_name.py"


def _load_script(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def branch_name():
    return _load_script("check_branch_name", SCRIPT)


@pytest.mark.parametrize(
    "name",
    [
        "main",
        "vibe/checke-die-abweichungen-in-issue-251",
        "vibe/cod-01-rev-14-review-gates-5f6dbc",
        "dependabot/github_actions/minor-patch-e3816ebe21",
        "dependabot/uv/uv-build-gte-0.13.17-and-lt-0.14.0",
        "release/v0.10.0",
        "maint/finalize-v1.2.3",
        "maint/bump-to-v1.2.3",
        "hotfix/v1.2.4",
        "fix/251-branch-name-check",
        "feature/user-authentication",
        "jk/251-short-description",
    ],
)
def test_valid_branch_names(branch_name, name):
    assert branch_name.validate_branch(name) == []


@pytest.mark.parametrize(
    "name",
    [
        "Feature/foo",
        "fix/",
        "fix",
        "vibe",
        "vibe/Invalid_Slug",
        "vibe/a/b",
        "dependabot/uv",
        "dependabot/uv/Too-Many/Segments",
        "random/foo-bar",
        "upstream/foo",
        "fix/Foo-Bar",
        "jk/v1.2.3",
        "feat/issue-42-short-description",
        "bugfix/login-issue",
    ],
)
def test_invalid_branch_names(branch_name, name):
    assert branch_name.validate_branch(name)


@pytest.mark.parametrize(
    ("name", "replacement"),
    [
        ("feat/issue-42-short-description", "feature"),
        ("bugfix/login-issue", "fix"),
    ],
)
def test_forbidden_prefix_names_the_replacement(branch_name, name, replacement):
    errors = branch_name.validate_branch(name)
    assert len(errors) == 1
    assert "EG-DEV-21" in errors[0]
    assert replacement in errors[0]


def test_main_skips_events_without_head_ref(branch_name, monkeypatch):
    monkeypatch.delenv("BRANCH_NAME", raising=False)
    assert branch_name.main() == 0


def test_main_rejects_invalid_branch(branch_name, monkeypatch):
    monkeypatch.setenv("BRANCH_NAME", "random/foo-bar")
    assert branch_name.main() == 1


def test_main_accepts_valid_branch(branch_name, monkeypatch):
    monkeypatch.setenv("BRANCH_NAME", "fix/251-branch-name-check")
    assert branch_name.main() == 0


def test_ci_wires_branch_name_as_its_own_gate_job(branch_name):
    workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "  branch-name:\n    name: branch-name" in workflow
    assert "BRANCH_NAME: ${{ github.head_ref }}" in workflow
    assert "python3 .github/scripts/check_branch_name.py" in workflow
