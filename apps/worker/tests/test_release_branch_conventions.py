# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the release automation's branch-name contract (two-PR mainline)."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
RELEASE_FILES = (
    "AGENTS.md",
    "OPERATIONS.md",
    "OPERATIONS.de.md",
    "RELEASE.md",
    "RELEASE.de.md",
    ".github/scripts/prepare_release.py",
    ".github/scripts/bump_unreleased.py",
    ".github/scripts/release_tag.py",
    ".github/workflows/pr-enable-autocomplete.yaml",
    ".github/workflows/release-tag.yml",
)
REMOVED_FLOW_FILES = (
    ".github/workflows/release-invoke.yml",
    ".github/workflows/release-finalize.yml",
    ".github/scripts/release_guards.py",
    ".github/scripts/release_rebase.py",
    ".github/scripts/finalize_release.py",
    ".github/scripts/release_finalize.py",
)


def test_release_files_avoid_legacy_branch_prefixes() -> None:
    for relative in RELEASE_FILES:
        text = (REPO_ROOT / relative).read_text(encoding="utf-8")
        assert "release-flow/" not in text, relative


def test_removed_flow_v2_files_are_gone() -> None:
    for relative in REMOVED_FLOW_FILES:
        assert not (REPO_ROOT / relative).exists(), relative


def test_release_tag_workflow_targets_main_without_flow_branches() -> None:
    workflow = (REPO_ROOT / ".github/workflows/release-tag.yml").read_text(
        encoding="utf-8"
    )
    assert "branches: [main]" in workflow
    assert "wait-ci" in workflow
    assert "secrets.RELEASE_TOKEN" in workflow
    assert "release/v" not in workflow
    assert "maint/" not in workflow


def test_autocomplete_only_targets_main() -> None:
    workflow = (REPO_ROOT / ".github/workflows/pr-enable-autocomplete.yaml").read_text(
        encoding="utf-8"
    )
    assert "github.event.pull_request.base.ref == 'main'" in workflow
    assert "release/" not in workflow
    assert "maint/" not in workflow
