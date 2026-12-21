# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the release automation's branch-name contract."""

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
    ".github/scripts/finalize_release.py",
    ".github/scripts/release_rebase.py",
    ".github/workflows/pr-enable-autocomplete.yaml",
    ".github/workflows/release-finalize.yml",
    ".github/workflows/release-invoke.yml",
)


def test_release_files_use_maint_branch_prefix() -> None:
    for relative in RELEASE_FILES:
        text = (REPO_ROOT / relative).read_text(encoding="utf-8")
        assert "release-flow/" not in text, relative


def test_release_invoke_checks_out_maint_branches() -> None:
    workflow = (REPO_ROOT / ".github/workflows/release-invoke.yml").read_text(
        encoding="utf-8"
    )
    expected = (
        'git checkout -b "maint/finalize-v$next" "release/v$next"',
        'git checkout -b "maint/bump-to-v$next" "maint/finalize-v$next"',
        '--head "maint/finalize-v$next"',
        '--head "maint/bump-to-v$next"',
    )
    for snippet in expected:
        assert snippet in workflow


def test_release_finalize_rebases_maint_branches() -> None:
    workflow = (REPO_ROOT / ".github/workflows/release-finalize.yml").read_text(
        encoding="utf-8"
    )
    assert (
        'FINALIZE_BRANCH="maint/finalize-$version" '
        'BUMP_BRANCH="maint/bump-to-$version"' in workflow
    )
