# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the odf-text-to-pdf workflow: helpers, faked-activity runs, faked soffice."""

import asyncio
import json
import pathlib
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from temporalio.testing import WorkflowEnvironment
from worker.workflows.odf.steps.common import split_entries
from worker.workflows.odf.steps.odf_text_to_pdf import (
    OdfTextToPdfInput,
    OdfTextToPdfWorkflow,
)
from worker.workflows.util.convert import (
    build_soffice_command,
    is_odf_presentation_name,
    is_odf_spreadsheet_name,
    is_odf_text_name,
    looks_like_pdf,
    pdf_target_name,
    run_soffice,
)

pytestmark = pytest.mark.integration

LISTING: dict[str, Any] = {
    "kind": "folder",
    "files": [
        {"name": "Letter.odt", "path": "/D/Letter.odt", "size": 5000},
        {"name": "Template.OTT", "path": "/D/Template.OTT", "size": 6000},
    ],
    "total": 2,
    "truncated": False,
}


def _write_calls(record_path: str, entry: dict[str, Any]) -> None:
    with open(record_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def _read_calls(record_path: str) -> list[dict[str, Any]]:
    record = Path(record_path)
    if not record.exists():
        return []
    return [
        json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()
    ]


def _make_fakes(
    record_path: str, listing: dict[str, Any], processed: dict[str, dict[str, Any]]
) -> list[Callable[..., Any]]:
    @workflows.activity(name="odf-list-targets")
    async def fake_list(
        target_path: str, recursive: bool, connector: str = "", format: str = "text"
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "list",
                "target": target_path,
                "recursive": recursive,
                "format": format,
            },
        )
        return listing

    @workflows.activity(name="odf-convert-file")
    async def fake_convert(
        entry: dict[str, Any],
        apply_changes: bool,
        connector: str = "",
        substitute_missing_fonts: dict[str, str] | None = None,
        replace_missing_glyphs: dict[str, str] | None = None,
        expected_pages: int | dict[str, int] | None = None,
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "convert",
                "path": entry["path"],
                "apply": apply_changes,
            },
        )
        return dict(
            processed.get(
                entry["path"],
                {
                    "path": entry["path"],
                    "output": entry["path"].rsplit(".", 1)[0] + ".pdf",
                    "action": "converted",
                    "size": entry["size"],
                    "size_after": 9000,
                },
            )
        )

    return [fake_list, fake_convert]


async def _run(
    temporal_env: WorkflowEnvironment,
    record_path: str,
    wf_input: OdfTextToPdfInput,
    processed: dict[str, dict[str, Any]] | None = None,
    listing: dict[str, Any] | None = None,
) -> Any:
    fakes = _make_fakes(record_path, listing or LISTING, processed or {})
    async with create_test_worker(
        temporal_env, [OdfTextToPdfWorkflow], activities=fakes
    ):
        raw = await temporal_env.client.execute_workflow(
            OdfTextToPdfWorkflow.run,
            wf_input,
            id=f"test-odf-{Path(record_path).stem}",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        return raw["result"] if isinstance(raw, dict) and "result" in raw else raw


def test_is_odf_text_name() -> None:
    assert is_odf_text_name("Letter.odt")
    assert is_odf_text_name("Template.OTT")
    assert not is_odf_text_name("Sheet.ods")
    assert not is_odf_text_name("Slides.odp")
    assert not is_odf_text_name("Scan.pdf")
    assert not is_odf_text_name("notes.txt")


def test_is_odf_spreadsheet_name() -> None:
    assert is_odf_spreadsheet_name("Sheet.ods")
    assert is_odf_spreadsheet_name("Template.OTS")
    assert not is_odf_spreadsheet_name("Letter.odt")
    assert not is_odf_spreadsheet_name("Slides.odp")


def test_is_odf_presentation_name() -> None:
    assert is_odf_presentation_name("Slides.odp")
    assert is_odf_presentation_name("Template.OTP")
    assert not is_odf_presentation_name("Letter.odt")
    assert not is_odf_presentation_name("Sheet.ods")


def test_pdf_target_name() -> None:
    assert pdf_target_name("Letter.odt") == "Letter.pdf"
    assert pdf_target_name("Template.OTT") == "Template.pdf"
    assert pdf_target_name("noext") == "noext.pdf"


def test_looks_like_pdf(tmp_path: Path) -> None:
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.7 fake")
    assert looks_like_pdf(str(pdf))
    other = tmp_path / "b.odt"
    other.write_bytes(b"PK\x03\x04 zip-ish")
    assert not looks_like_pdf(str(other))


def test_build_soffice_command() -> None:
    cmd = build_soffice_command("/tmp/w/Letter.odt", "/tmp/w/out")
    assert cmd[0] == "soffice"
    assert "--headless" in cmd
    assert cmd[cmd.index("--convert-to") + 1] == "pdf"
    assert cmd[cmd.index("--outdir") + 1] == "/tmp/w/out"
    assert cmd[-1] == "/tmp/w/Letter.odt"


def test_split_entries_skips_originals_and_non_odf() -> None:
    entries = [
        {"name": "A.odt", "size": 10},
        {"name": "B.pdf", "size": 20},
        {"name": ".originals", "isDir": True},
        {"name": "sub", "isDir": True},
        {"name": "C.ott", "size": 30},
    ]
    files, subfolders = split_entries("/D", entries, is_odf_text_name)
    assert [f["name"] for f in files] == ["A.odt", "C.ott"]
    assert files[0]["path"] == "/D/A.odt"
    assert subfolders == ["/D/sub"]


class _FakeStream:
    def __init__(self, data: bytes):
        self._data = data

    async def read(self) -> bytes:
        return self._data


class _FakeProc:
    def __init__(
        self,
        returncode: int = 0,
        stdout: bytes = b"",
        stderr: bytes = b"",
        hang: bool = False,
    ):
        self.returncode = returncode
        self.stdout = _FakeStream(stdout)
        self.stderr = _FakeStream(stderr)
        self.killed = False
        self._hang = hang

    async def wait(self) -> int:
        while self._hang and not self.killed:
            await asyncio.sleep(0.01)
        return self.returncode

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


class TestRunSofficeWithFakedProcess:
    """run_soffice subprocess handling without a real libreoffice binary."""

    def _install(
        self,
        monkeypatch: pytest.MonkeyPatch,
        proc: _FakeProc | None = None,
        exc: Exception | None = None,
        write_output: bool = False,
    ) -> None:
        from worker.workflows.util import convert

        monkeypatch.setattr(convert, "activity_heartbeat", lambda payload: None)
        monkeypatch.setattr(convert, "HEARTBEAT_INTERVAL_S", 0.01)

        async def fake_exec(*cmd: str, **kwargs: Any) -> _FakeProc | None:
            if exc is not None:
                raise exc
            if write_output:
                await asyncio.to_thread(pathlib.Path(cmd[-1]).write_bytes, b"%PDF-fake")
            return proc

        monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    def test_success(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        out = tmp_path / "out.pdf"
        self._install(monkeypatch, proc=_FakeProc(0), write_output=True)
        run = asyncio.run(run_soffice(["soffice", str(out)], str(out)))
        assert run == {"ok": True, "error": None}

    def test_nonzero_exit_reports_output(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        out = tmp_path / "out.pdf"
        self._install(
            monkeypatch, proc=_FakeProc(1, stderr=b"convert failed"), write_output=True
        )
        run = asyncio.run(run_soffice(["soffice", str(out)], str(out)))
        assert run["ok"] is False
        assert "convert failed" in run["error"]

    def test_missing_binary(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        self._install(monkeypatch, exc=FileNotFoundError())
        run = asyncio.run(run_soffice(["soffice"], str(tmp_path / "out.pdf")))
        assert run["ok"] is False
        assert "not installed" in run["error"]

    def test_timeout_kills_process(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        proc = _FakeProc(0, hang=True)
        self._install(monkeypatch, proc=proc)
        run = asyncio.run(
            run_soffice(["soffice"], str(tmp_path / "out.pdf"), timeout_s=0)
        )
        assert run["ok"] is False
        assert "timeout" in run["error"]
        assert proc.killed is True


async def test_default_converts_all_targets(
    temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    result = await _run(
        temporal_env,
        record_path,
        OdfTextToPdfInput(target_path="/D", apply_changes=True),
    )
    assert result["kind"] == "folder"
    assert result["applied"] is True
    assert [a["action"] for a in result["actions"]] == ["converted", "converted"]
    calls = _read_calls(record_path)
    assert calls[0]["activity"] == "list"
    assert calls[0]["format"] == "text"
    assert {c["path"] for c in calls if c["activity"] == "convert"} == {
        "/D/Letter.odt",
        "/D/Template.OTT",
    }


async def test_dry_run_plans_without_converting(
    temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    result = await _run(
        temporal_env,
        record_path,
        OdfTextToPdfInput(target_path="/D", apply_changes=False),
        processed={
            "/D/Letter.odt": {
                "path": "/D/Letter.odt",
                "output": "/D/Letter.pdf",
                "action": "planned",
            }
        },
    )
    assert result["applied"] is False
    actions = {a["path"]: a for a in result["actions"]}
    assert actions["/D/Letter.odt"]["action"] == "planned"
    assert actions["/D/Letter.odt"]["output"] == "/D/Letter.pdf"
    calls = _read_calls(record_path)
    assert all(c["apply"] is False for c in calls if c["activity"] == "convert")


async def test_unknown_connector_is_an_error_without_activities(
    temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    result = await _run(
        temporal_env,
        record_path,
        OdfTextToPdfInput(target_path="/D", connector="nope"),
    )
    assert result["kind"] == "error"
    assert "unknown connector" in result["error"]
    assert _read_calls(record_path) == []


async def test_empty_folder_reports_no_files(
    temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    empty = {"kind": "folder", "files": [], "total": 0, "truncated": False}
    result = await _run(
        temporal_env,
        record_path,
        OdfTextToPdfInput(target_path="/D"),
        listing=empty,
    )
    assert result["actions"] == []
    assert "no ODF text files" in result["note"]


def test_workflows_are_discovered_in_odf_area() -> None:
    classes = workflows.discover_all_workflows_in_package("worker.workflows.odf")
    names = sorted(workflows.get_workflow_definition(c).name for c in classes)
    assert names == [
        "odf-presentation-to-pdf",
        "odf-spreadsheet-to-pdf",
        "odf-text-to-pdf",
    ]


def test_input_schema_documents_defaults() -> None:
    schema = OdfTextToPdfInput.model_json_schema()["properties"]
    assert schema["recursive"]["default"] is False
    assert schema["apply_changes"]["default"] is True
    assert schema["connector"]["default"] == ""
