# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Behavior test for the dev entrypoint (worker.entrypoints.dev.main)."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from worker.entrypoints import dev

pytestmark = pytest.mark.unit


def test_main_chdirs_to_repo_root_and_exits_with_serve_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    def fake_serve(cmd: Sequence[str], watch: Sequence[str | Path]) -> int:
        calls["cmd"] = cmd
        calls["watch"] = watch
        return 7

    monkeypatch.setattr(dev, "serve", fake_serve)
    monkeypatch.setattr(os, "chdir", lambda path: calls.setdefault("chdir", path))

    with pytest.raises(SystemExit) as excinfo:
        dev.main()

    assert excinfo.value.code == 7
    assert calls["chdir"] == dev.ROOT
    assert calls["cmd"] == dev.SERVE
    assert calls["watch"] == dev.WATCH
