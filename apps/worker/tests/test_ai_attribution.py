# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for AI attribution consistency enforcement (EG-GIT-21)."""

import importlib.util
import io
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
SCRIPT = REPO_ROOT / "tools" / "check_ai_attribution.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("check_ai_attribution", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def attribution():
    return _load_script()


def run_check(attribution, commits):
    """Run main() against synthetic commits; return (status, output)."""
    output = io.StringIO()
    with (
        patch.object(attribution, "get_commits", return_value=commits),
        patch.object(sys, "argv", ["check_ai_attribution.py", "base", "head"]),
        redirect_stdout(output),
    ):
        status = attribution.main()
    return status, output.getvalue()


def test_human_author_and_ai_coauthor_pass(attribution):
    commits = [
        (
            "Example Developer",
            "dev@example.com",
            (
                "feat(scope): add endpoint\n\n"
                "Co-Authored-By: Mistral Vibe <vibe@mistral.ai>\n"
                "AI: example-model-1-0"
            ),
        )
    ]
    status, _ = run_check(attribution, commits)
    assert status == 0


def test_ai_author_and_human_coauthor_pass(attribution):
    commits = [
        (
            "Mistral Vibe",
            "vibe@mistral.ai",
            (
                "feat(scope): add endpoint\n\n"
                "Co-Authored-By: Example Developer <dev@example.com>\n"
                "AI: example-model-1-0"
            ),
        )
    ]
    status, _ = run_check(attribution, commits)
    assert status == 0


def test_commit_without_ai_needs_no_attribution(attribution):
    commits = [("Example Developer", "dev@example.com", "fix(scope): correct parsing")]
    status, _ = run_check(attribution, commits)
    assert status == 0


@pytest.mark.parametrize(
    "commit",
    [
        (
            "Example Developer",
            "dev@example.com",
            "feat(scope): add endpoint\n\nCo-Authored-By: Mistral Vibe <vibe@mistral.ai>",
        ),
        (
            "Mistral Vibe",
            "vibe@mistral.ai",
            "feat(scope): add endpoint\n\nAI: example-model-1-0",
        ),
        ("Mistral Vibe", "vibe@mistral.ai", "feat(scope): add endpoint"),
        (
            "Example Developer",
            "dev@example.com",
            "feat(scope): add endpoint\n\nAI: example-model-1-0",
        ),
    ],
)
def test_incomplete_ai_attribution_fails(attribution, commit):
    status, output = run_check(attribution, [commit])
    assert status == 1
    assert "ERROR" in output


def test_get_commits_parses_git_records(attribution):
    result = subprocess.CompletedProcess(
        args=["git"],
        returncode=0,
        stdout=(
            " Example Developer \x1f dev@example.com \x1f feat(scope): add endpoint "
            "\x1e\x1einvalid\x1e"
        ),
        stderr="",
    )
    with patch.object(attribution.subprocess, "run", return_value=result) as run:
        commits = attribution.get_commits("base", "head")
    assert commits == [
        ("Example Developer", "dev@example.com", "feat(scope): add endpoint")
    ]
    run.assert_called_once_with(
        ["git", "log", "--format=%an%x1f%ae%x1f%B%x1e", "base..head"],
        capture_output=True,
        text=True,
        check=True,
    )


def test_ai_tool_name_matching(attribution):
    assert attribution.matches_ai_tool("GitHub Copilot", "user@example.com")
    assert attribution.matches_ai_tool("Mistral Vibe", "vibe@mistral.ai")
    assert not attribution.matches_ai_tool("Example Developer", "dev@example.com")
    assert not attribution.matches_ai_tool("dependabot[bot]", "noreply@github.com")


def test_main_rejects_invalid_argument_count(attribution):
    with (
        patch.object(sys, "argv", ["check_ai_attribution.py"]),
        redirect_stdout(io.StringIO()),
    ):
        assert attribution.main() == 1
