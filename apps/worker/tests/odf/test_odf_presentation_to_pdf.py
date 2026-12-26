# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the odf-presentation-to-pdf workflow (ODP/OTP -> PDF)."""

import json
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from temporalio.testing import WorkflowEnvironment
from worker.workflows.odf.steps.common import split_entries
from worker.workflows.odf.steps.odf_presentation_to_pdf import (
    OdfPresentationToPdfInput,
    OdfPresentationToPdfWorkflow,
)
from worker.workflows.util.convert import is_odf_presentation_name

pytestmark = pytest.mark.integration


LISTING: dict[str, Any] = {
    "kind": "folder",
    "files": [
        {"name": "Slides.odp", "path": "/D/Slides.odp", "size": 9000},
        {"name": "Template.OTP", "path": "/D/Template.OTP", "size": 9500},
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
    record_path: str, listing: dict[str, Any]
) -> list[Callable[..., Any]]:
    @workflows.activity(name="odf-list-targets")
    async def fake_list(
        target_path: str, recursive: bool, connector: str = "", format: str = "text"
    ) -> dict[str, Any]:
        _write_calls(record_path, {"activity": "list", "format": format})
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
            {"activity": "convert", "path": entry["path"], "apply": apply_changes},
        )
        action = "converted" if apply_changes else "planned"
        return {
            "path": entry["path"],
            "output": entry["path"].rsplit(".", 1)[0] + ".pdf",
            "action": action,
            "size": entry["size"],
        }

    return [fake_list, fake_convert]


async def _run(
    temporal_env: WorkflowEnvironment,
    record_path: str,
    wf_input: OdfPresentationToPdfInput,
    listing: dict[str, Any] | None = None,
) -> Any:
    fakes = _make_fakes(record_path, listing or LISTING)
    async with create_test_worker(
        temporal_env, [OdfPresentationToPdfWorkflow], activities=fakes
    ):
        raw = await temporal_env.client.execute_workflow(
            OdfPresentationToPdfWorkflow.run,
            wf_input,
            id=f"test-odf-{Path(record_path).stem}",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        return raw["result"] if isinstance(raw, dict) and "result" in raw else raw


def test_split_entries_selects_presentations_only() -> None:
    entries = [
        {"name": "A.odp", "size": 10},
        {"name": "B.odt", "size": 20},
        {"name": "C.ods", "size": 30},
        {"name": "D.otp", "size": 40},
        {"name": ".originals", "isDir": True},
    ]
    files, subfolders = split_entries("/D", entries, is_odf_presentation_name)
    assert [f["name"] for f in files] == ["A.odp", "D.otp"]
    assert subfolders == []


async def test_converts_with_presentation_format(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    result = await _run(
        temporal_env,
        record_path,
        OdfPresentationToPdfInput(target_path="/D", apply_changes=True),
    )
    assert result["kind"] == "folder"
    assert result["applied"] is True
    assert [a["action"] for a in result["actions"]] == ["converted", "converted"]
    calls = _read_calls(record_path)
    assert calls[0]["activity"] == "list"
    assert calls[0]["format"] == "presentation"


async def test_dry_run_plans(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    result = await _run(
        temporal_env,
        record_path,
        OdfPresentationToPdfInput(target_path="/D", apply_changes=False),
    )
    assert result["applied"] is False
    assert all(a["action"] == "planned" for a in result["actions"])


async def test_empty_folder_reports_no_presentation_files(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    empty = {"kind": "folder", "files": [], "total": 0, "truncated": False}
    result = await _run(
        temporal_env,
        record_path,
        OdfPresentationToPdfInput(target_path="/D"),
        listing=empty,
    )
    assert result["actions"] == []
    assert "no ODF presentation files (.odp/.otp) found" in result["note"]


async def test_unknown_connector_is_an_error(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    result = await _run(
        temporal_env,
        record_path,
        OdfPresentationToPdfInput(target_path="/D", connector="nope"),
    )
    assert result["kind"] == "error"
    assert "unknown connector" in result["error"]
    assert _read_calls(record_path) == []


def test_input_schema_documents_defaults() -> None:
    schema = OdfPresentationToPdfInput.model_json_schema()["properties"]
    assert schema["recursive"]["default"] is False
    assert schema["apply_changes"]["default"] is True
    assert schema["connector"]["default"] == ""
