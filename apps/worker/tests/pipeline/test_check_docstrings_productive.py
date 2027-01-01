# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the productive-code docstring gate (issue #301)."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
SCRIPT = REPO_ROOT / ".github/scripts/check_docstrings_productive.py"


def _load_script(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def gate() -> Any:
    return _load_script("check_docstrings_productive", SCRIPT)


def test_current_scoped_sources_pass_presence_check(gate: Any) -> None:
    for target in (
        "apps/worker/src",
        "packages/py/cli/src",
        "packages/py/env/src",
        "packages/py/utils/src",
        ".github/scripts",
        "tools",
    ):
        for path in sorted((REPO_ROOT / target).rglob("*.py")):
            assert gate.presence_errors(path) == [], (
                f"{path}: {gate.presence_errors(path)}"
            )


def test_missing_private_function_docstring_fails(gate: Any, tmp_path: Path) -> None:
    target = tmp_path / "pkg" / "mod.py"
    target.parent.mkdir(parents=True)
    target.write_text(
        '"""Module docstring."""\n\n\ndef _private() -> None:\n    pass\n',
        encoding="utf-8",
    )
    errors = gate.presence_errors(target)
    assert any("function _private has no docstring" in e for e in errors)


def test_missing_class_docstring_fails(gate: Any, tmp_path: Path) -> None:
    target = tmp_path / "pkg" / "mod.py"
    target.parent.mkdir(parents=True)
    target.write_text(
        '"""Module docstring."""\n\n\nclass Foo:\n    pass\n',
        encoding="utf-8",
    )
    errors = gate.presence_errors(target)
    assert any("class Foo has no docstring" in e for e in errors)


def test_class_with_fields_but_no_attributes_section_fails(
    gate: Any, tmp_path: Path
) -> None:
    target = tmp_path / "pkg" / "mod.py"
    target.parent.mkdir(parents=True)
    target.write_text(
        '"""Module docstring."""\n\n\nclass Foo:\n    """A class."""\n\n    bar: str = "x"\n',
        encoding="utf-8",
    )
    errors = gate.presence_errors(target)
    assert any("no Attributes section" in e for e in errors)


def test_complete_fixture_passes_presence_check(
    gate: Any, tmp_path: Path
) -> None:
    target = tmp_path / "pkg" / "mod.py"
    target.parent.mkdir(parents=True)
    target.write_text(
        '"""Module docstring."""\n'
        "\n"
        "\n"
        "class Foo:\n"
        '    """A class.\n'
        "\n"
        "    Attributes:\n"
        "        bar (str): A field.\n"
        '    """\n'
        "\n"
        "    bar: str = 'x'\n"
        "\n"
        "    def method(self) -> None:\n"
        '        """Do something."""\n',
        encoding="utf-8",
    )
    assert gate.presence_errors(target) == []


def test_missing_module_docstring_fails(gate: Any, tmp_path: Path) -> None:
    target = tmp_path / "pkg" / "mod.py"
    target.parent.mkdir(parents=True)
    target.write_text("x = 1\n", encoding="utf-8")
    errors = gate.presence_errors(target)
    assert any("module has no docstring" in e for e in errors)


@pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None
    or importlib.util.find_spec("pydoclint") is None,
    reason="ruff/pydoclint not installed; the full gate runs in CI with the pinned toolchain",
)
def test_gate_script_passes_on_current_scoped_sources() -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "apps/worker/src",
            "packages/py/cli/src",
            "packages/py/env/src",
            "packages/py/utils/src",
            ".github/scripts",
            "tools",
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None
    or importlib.util.find_spec("pydoclint") is None,
    reason="ruff/pydoclint not installed; the full gate runs in CI with the pinned toolchain",
)
def test_missing_arg_type_hint_fails_gate(tmp_path: Path) -> None:
    target = tmp_path / "pkg" / "mod.py"
    target.parent.mkdir(parents=True)
    target.write_text(
        '"""Module docstring."""\n'
        "\n"
        "\n"
        "def func(arg: str) -> None:\n"
        '    """Do something.\n'
        "\n"
        "    Args:\n"
        "        arg: The argument.\n"
        '    """\n',
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path)],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr


def test_eg_workflow_wires_productive_docstring_gate() -> None:
    workflow = (REPO_ROOT / ".github/workflows/eg-pipeline.yml").read_text(encoding="utf-8")
    assert "check_docstrings_productive.py" in workflow
    assert "apps/worker/src" in workflow
    assert "packages/py/cli/src" in workflow
    assert "packages/py/env/src" in workflow
    assert "packages/py/utils/src" in workflow
    assert ".github/scripts" in workflow
    assert "tools" in workflow
