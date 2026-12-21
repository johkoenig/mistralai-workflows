# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the generic SPDX header check."""

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
SCRIPT = REPO_ROOT / ".github/scripts/check_spdx_headers.py"


def _load_header_module():
    spec = importlib.util.spec_from_file_location("check_spdx_headers", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def headers():
    return _load_header_module()


def test_current_repository_has_generic_headers(headers):
    files = headers.tracked_files(REPO_ROOT)
    assert headers.header_errors(REPO_ROOT, files) == []


def test_comment_styles_and_exemptions(headers):
    assert headers.comment_style(Path("module.py")) == "hash"
    assert headers.comment_style(Path("workflow.yml")) == "hash"
    assert headers.comment_style(Path("README.md")) == "html"
    assert headers.comment_style(Path("commitlint.config.mjs")) == "javascript"
    assert headers.comment_style(Path("Dockerfile.worker")) == "hash"
    assert headers.comment_style(Path(".gitignore")) == "hash"
    assert headers.comment_style(Path(".agents/skills/example.py")) is None
    assert headers.comment_style(Path("uv.lock")) is None
    assert headers.comment_style(Path("bun.lock")) is None
    assert headers.comment_style(Path("package.json")) is None
    assert headers.comment_style(Path("LICENSE")) is None
    assert headers.comment_style(Path("worker/py.typed")) is None
    assert headers.comment_style(Path(".python-version")) is None
    assert headers.comment_style(Path("fixture.pdf")) is None


def test_valid_headers_in_every_style(headers, tmp_path):
    license_line = headers.LICENSE_HEADER
    copyright_line = headers.COPYRIGHT_HEADER
    files = {
        "module.py": f'# {license_line}\n# {copyright_line}\n\n"""Docstring."""\n',
        "README.md": f"<!-- {license_line} -->\n\n<!-- {copyright_line} -->\n\n# Title\n",
        "commitlint.config.mjs": f"// {license_line}\n// {copyright_line}\n",
        "Dockerfile.worker": (
            f"# syntax=docker/dockerfile:1\n# {license_line}\n# {copyright_line}\nFROM python:3.15\n"
        ),
    }
    for name, content in files.items():
        (tmp_path / name).write_text(content, encoding="utf-8")
    assert headers.header_errors(tmp_path, [Path(name) for name in files]) == []


def test_missing_and_non_generic_headers_are_reported(headers, tmp_path):
    module = tmp_path / "module.py"
    module.write_text('"""Docstring."""\n', encoding="utf-8")
    assert headers.header_errors(tmp_path, [Path("module.py")]) == [
        f"missing {headers.LICENSE_HEADER}: module.py",
        f"missing {headers.COPYRIGHT_HEADER}: module.py",
    ]
    module.write_text(
        f"# {headers.LICENSE_HEADER}\n# SPDX-FileCopyrightText: 2026 Another holder\n",
        encoding="utf-8",
    )
    assert headers.header_errors(tmp_path, [Path("module.py")]) == [
        f"missing {headers.COPYRIGHT_HEADER}: module.py"
    ]
