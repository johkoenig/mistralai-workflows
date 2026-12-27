# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the two-PR mainline release scripts in .github/scripts."""

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
SCRIPTS = REPO_ROOT / ".github" / "scripts"

PYPROJECT_TEMPLATE = '[project]\nname = "demo"\nversion = "{version}"\n'
CHANGELOG_TEMPLATE = """# Changelog

## Unreleased

### Added

- An entry. ([#1](https://github.com/johkoenig/mistralai-workflows/issues/1))
### Changed

### Deprecated

### Removed

### Fixed

### Security

## [0.10.0] - 2026-11-01

- Older entry. ([#2](https://github.com/johkoenig/mistralai-workflows/issues/2))

[0.10.0]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.10.0
"""


def _load_script(name: str) -> Any:
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def release_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A synthetic workspace with five pyprojects and two changelogs."""
    module = _load_script("prepare_release")
    pyprojects = []
    for relative in module.PYPROJECTS:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            PYPROJECT_TEMPLATE.format(version="0.10.1.dev0"), encoding="utf-8"
        )
        pyprojects.append(path)
    changelogs = []
    for name in ("CHANGELOG.md", "CHANGELOG.de.md"):
        path = tmp_path / name
        path.write_text(CHANGELOG_TEMPLATE, encoding="utf-8")
        changelogs.append(path)
    monkeypatch.setattr(module, "PYPROJECTS", pyprojects)
    monkeypatch.setattr(module, "CHANGELOGS", changelogs)
    return module


def test_prepare_release_rolls_versions_and_changelogs(
    release_repo: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["prepare_release.py", "0.10.1"])
    release_repo.main()
    for path in release_repo.PYPROJECTS:
        assert 'version = "0.10.1"' in path.read_text(encoding="utf-8")
    for path in release_repo.CHANGELOGS:
        text = path.read_text(encoding="utf-8")
        assert "## Unreleased" not in text
        assert "## [0.10.1] - " in text
        assert "### Changed" not in text  # empty categories are stripped
        assert "An entry." in text
        assert (
            "[0.10.1]: https://github.com/johkoenig/mistralai-workflows/releases/tag/v0.10.1"
            in text
        )
        assert text.index("[0.10.0]:") < text.index("[0.10.1]:")


def test_prepare_release_rejects_disagreeing_workspace(
    release_repo: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    release_repo.PYPROJECTS[0].write_text(
        PYPROJECT_TEMPLATE.format(version="0.10.2.dev0"), encoding="utf-8"
    )
    monkeypatch.setattr(sys, "argv", ["prepare_release.py", "0.10.1"])
    with pytest.raises(SystemExit, match="disagree"):
        release_repo.main()


def test_prepare_release_rejects_invalid_usage(
    release_repo: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["prepare_release.py", "0.10.1rc1"])
    with pytest.raises(SystemExit, match="usage"):
        release_repo.main()


def test_prepare_release_rejects_duplicate_heading(
    release_repo: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    release_repo.CHANGELOGS[0].write_text(
        CHANGELOG_TEMPLATE + "\n## [0.10.1] - 2026-12-26\n\n- Existing.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["prepare_release.py", "0.10.1"])
    with pytest.raises(SystemExit, match="already exists"):
        release_repo.main()


def test_bump_unreleased_dev_version_and_idempotency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_script("bump_unreleased")
    assert module.dev_version("1.2.3") == "1.2.4.dev0"
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# Changelog\n\n## [1.2.3] - 2026-12-26\n\n- Entry.\n", encoding="utf-8"
    )
    monkeypatch.setattr(module, "CHANGELOGS", [changelog])
    monkeypatch.setattr(module, "PYPROJECTS", [])
    monkeypatch.setenv("RELEASE_VERSION", "1.2.3")
    assert module.main() == 0
    text = changelog.read_text(encoding="utf-8")
    assert text.count("## Unreleased") == 1
    assert text.index("## Unreleased") < text.index("## [1.2.3]")
    for category in ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security"):
        assert f"### {category}" in text
    assert module.main() == 0  # idempotent: no duplicate block
    assert changelog.read_text(encoding="utf-8").count("## Unreleased") == 1


def test_release_tag_version_helpers() -> None:
    module = _load_script("release_tag")
    assert module.is_final_version("1.2.3")
    assert not module.is_final_version("1.2.4.dev0")
    assert not module.is_final_version("1.2.3rc1")
    assert module.version_key("v1.10.0") > module.version_key("1.9.9")
    with pytest.raises(module.ReleaseError, match="malformed"):
        module.version_key("1.2")


def test_release_tag_validate_changelog() -> None:
    module = _load_script("release_tag")
    text = CHANGELOG_TEMPLATE.replace(
        "## Unreleased\n\n### Added\n\n- An entry. ([#1](https://github.com/johkoenig/mistralai-workflows/issues/1))\n",
        "## [0.10.1] - 2026-12-26\n\n- An entry.\n",
    )
    notes = module.validate_changelog(text, "0.10.1", "CHANGELOG.md")
    assert "An entry." in notes
    assert "Older entry." not in notes
    with pytest.raises(module.ReleaseError, match="exactly one"):
        module.validate_changelog(text, "9.9.9", "CHANGELOG.md")
    with pytest.raises(module.ReleaseError, match="empty"):
        module.validate_changelog(
            "# Changelog\n\n## [0.10.1] - 2026-12-26\n\n## [0.10.0] - 2026-11-01\n",
            "0.10.1",
            "CHANGELOG.md",
        )


def test_release_tag_evaluate_check_runs() -> None:
    module = _load_script("release_tag")
    required = ("ci-gate", "DEV-50: all checks are green before merge")
    green = [
        {"id": 1, "name": "ci-gate", "status": "completed", "conclusion": "success"},
        {"id": 2, "name": "DEV-50: all checks are green before merge", "status": "completed", "conclusion": "success"},
    ]
    assert module.evaluate_check_runs(green, required) == "success"
    assert module.evaluate_check_runs(green[:1], required) == "pending"
    running = [green[0], {"id": 2, "name": "DEV-50: all checks are green before merge", "status": "in_progress"}]
    assert module.evaluate_check_runs(running, required) == "pending"
    failed = [
        green[0],
        {"id": 2, "name": "DEV-50: all checks are green before merge", "status": "completed", "conclusion": "failure"},
    ]
    assert module.evaluate_check_runs(failed, required) == "failed"
    newer_failure = failed + [
        {"id": 3, "name": "DEV-50: all checks are green before merge", "status": "completed", "conclusion": "success"}
    ]
    assert module.evaluate_check_runs(newer_failure, required) == "success"


def test_release_tag_detect_phase(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _load_script("release_tag")
    state = {"current": "0.10.1", "previous": "0.10.1.dev0"}

    def fake_versions(repo: str, commit: str) -> dict[str, str]:
        version = state["previous"] if commit == "b" * 40 else state["current"]
        return {path: version for path in module.PYPROJECT_PATHS}

    monkeypatch.setattr(module, "project_versions_at_commit", fake_versions)
    assert module.detect_phase("o/r", "a" * 40, "b" * 40, None) == ("release", "0.10.1")
    state["current"] = "0.10.2.dev0"
    assert module.detect_phase("o/r", "a" * 40, "b" * 40, None) == (
        "skip",
        "0.10.2.dev0",
    )
    state["current"] = "0.10.1"
    state["previous"] = "0.10.1"
    assert module.detect_phase("o/r", "a" * 40, "b" * 40, None) == ("skip", "0.10.1")
    assert module.detect_phase("o/r", "a" * 40, "b" * 40, "v0.10.1") == (
        "release",
        "0.10.1",
    )
