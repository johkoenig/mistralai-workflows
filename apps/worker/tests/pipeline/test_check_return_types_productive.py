# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the productive-code return type gate (issue #300).

Synthetic positive and negative controls prove both ratchet directions: new
bare-top-type return annotations fail, stale allowlist entries fail, and
documented dynamic-boundary entries pass.
"""

import importlib.util
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
SCRIPT = REPO_ROOT / ".github/scripts/check_return_types_productive.py"


def _load_script(name: str, path: Path) -> Any:
    """Load a repo script as a module without importing it as a package.

    Args:
        name (str): Module name for the loaded script.
        path (Path): Script file to load.

    Returns:
        Any: The loaded module.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def gate() -> Any:
    """The return type gate script loaded as a module."""
    return _load_script("check_return_types_productive", SCRIPT)


def _run_gate(
    gate: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sources: dict[str, str],
    allowlist: dict[tuple[str, str], str],
) -> int:
    """Run the gate's main() over a synthetic source tree.

    Args:
        gate (Any): The loaded gate module.
        tmp_path (Path): Synthetic repository root.
        monkeypatch (pytest.MonkeyPatch): Patching helper for module globals.
        sources (dict[str, str]): Relative file path to Python source mapping.
        allowlist (dict[tuple[str, str], str]): Allowlist to scan with.

    Returns:
        int: The gate's exit code.
    """
    for relative, source in sources.items():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
    monkeypatch.setattr(gate, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(gate, "TARGETS", ("src",))
    monkeypatch.setattr(gate, "ALLOWLIST", allowlist)
    return int(gate.main())


def test_repository_return_types_are_distinct(gate: Any) -> None:
    """Dogfood: the real first-party trees pass with the documented allowlist."""
    assert gate.main() == 0


def test_bare_top_type_return_fails(
    gate: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Negative control: a new bare-Any return outside the allowlist fails."""
    code = _run_gate(
        gate,
        tmp_path,
        monkeypatch,
        {
            "src/mod.py": "from typing import Any\n\n\ndef f() -> Any:\n    return None\n"
        },
        {},
    )
    assert code == 1
    assert "must not return Any" in capsys.readouterr().out


def test_allowlisted_boundary_passes(
    gate: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Positive control: a documented dynamic-boundary entry matches its finding."""
    code = _run_gate(
        gate,
        tmp_path,
        monkeypatch,
        {
            "src/mod.py": "from typing import Any\n\n\ndef f() -> Any:\n    return None\n"
        },
        {("src/mod.py", "f"): "test dynamic boundary"},
    )
    assert code == 0


def test_stale_allowlist_entry_fails(
    gate: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Ratchet: an allowlist entry without a matching finding fails."""
    code = _run_gate(
        gate,
        tmp_path,
        monkeypatch,
        {"src/mod.py": "def f() -> int:\n    return 1\n"},
        {("src/mod.py", "f"): "test dynamic boundary"},
    )
    assert code == 1
    assert "stale" in capsys.readouterr().out


def test_return_type_errors_banned_and_allowed(
    gate: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unit level: banned top-level names fail, parameterized generics pass."""
    target = tmp_path / "sample.py"
    target.write_text(
        "from typing import Any\n\n\ndef a() -> Any:\n    return None\n\n\ndef b() -> list[str]:\n    return []\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(gate, "REPO_ROOT", tmp_path)
    errors = gate.return_type_errors(target)
    assert [entry[2] for entry in errors] == ["a"]
