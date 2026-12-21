# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""The module entry point and the command mounting keep their contract.

`python -m cli` invokes the application, and every command module on disk is
mounted with its logging callback; both are exercised in-process (no
subprocess), with the discovery inputs faked.
"""

import runpy
import sys
from types import SimpleNamespace
from typing import Any

import pytest
import typer
from cli import main as cli_main
from typer.testing import CliRunner


def test_module_entry_point_prints_help(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.setattr(sys, "argv", ["cli", "--help"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("cli", run_name="__main__")
    assert exit_info.value.code == 0
    assert "Usage" in capsys.readouterr().out


def test_mounts_every_command_module_and_runs_the_callback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_app = typer.Typer()

    @fake_app.command()
    def hello() -> None:
        print("hello from the fake command")

    monkeypatch.setattr(
        cli_main,
        "pkgutil",
        SimpleNamespace(iter_modules=lambda path: [SimpleNamespace(name="hello")]),
    )
    monkeypatch.setattr(
        cli_main,
        "importlib",
        SimpleNamespace(import_module=lambda name: SimpleNamespace(app=fake_app)),
    )

    mounted_before = len(cli_main.app.registered_groups)
    cli_main._mount_commands()
    assert len(cli_main.app.registered_groups) == mounted_before + 1

    result = CliRunner().invoke(cli_main.app, ["hello"])
    assert result.exit_code == 0, result.output
    assert "hello from the fake command" in result.output

    del cli_main.app.registered_groups[mounted_before:]
