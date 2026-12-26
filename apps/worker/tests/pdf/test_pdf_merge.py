# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the pdf-merge workflow: ordered concatenation with faked activities."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from worker.workflows.pdf.steps.pdf_merge import (
    PdfMergeInput,
    PdfMergeWorkflow,
    default_output_path,
    validate_target_paths,
)
from worker.workflows.util.pdf_ops import concat_pdf_files

pytestmark = pytest.mark.integration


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


def _make_pdf(path: str, pages: int) -> None:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    with open(path, "wb") as handle:
        writer.write(handle)


def test_concat_pdf_files_order_and_ranges(tmp_path: Path) -> None:
    a = tmp_path / "a.pdf"
    b = tmp_path / "b.pdf"
    _make_pdf(str(a), 2)
    _make_pdf(str(b), 3)
    out = tmp_path / "out.pdf"
    total, ranges = concat_pdf_files([str(a), str(b)], str(out))
    assert total == 5
    assert ranges == [(1, 2), (3, 5)]

    from pypdf import PdfReader

    assert len(PdfReader(str(out)).pages) == 5


def test_validate_target_paths() -> None:
    entries = validate_target_paths(["/D/a.pdf", "/D/b.txt", "", "/D/C.PDF"])
    assert entries[0]["error"] is None
    assert entries[1]["error"] == "not a PDF: /D/b.txt"
    assert entries[2]["error"] == "path missing"
    assert entries[3]["error"] is None  # case-insensitive .pdf


def test_default_output_path() -> None:
    assert (
        default_output_path(["/D/2026 Doc Teil 1.pdf", "/D/x.pdf"])
        == "/D/2026 Doc Teil 1_merged.pdf"
    )
    assert default_output_path(["a.pdf", "b.pdf"]) == "a_merged.pdf"


def _make_fakes(
    record_path: str,
    info_inputs: list[dict[str, Any]] | None = None,
    folder_names: tuple[str, ...] = (),
    folder_exists: bool = True,
    concat_result: dict[str, Any] | None = None,
) -> list[Any]:
    @workflows.activity(name="merge-pdf-info")
    async def fake_info(target_paths: list[str], connector: str = "") -> dict[str, Any]:
        _write_calls(record_path, {"activity": "info", "paths": list(target_paths)})
        inputs = info_inputs
        if inputs is None:
            inputs = [{"path": p, "pages": 2} for p in target_paths]
        return {"inputs": inputs}

    @workflows.activity(name="merge-pdf-check-folder")
    async def fake_check(folder: str, connector: str = "") -> dict[str, Any]:
        _write_calls(record_path, {"activity": "check", "folder": folder})
        if not folder_exists:
            return {"exists": False, "names": [], "error": "not found"}
        return {"exists": True, "names": list(folder_names)}

    @workflows.activity(name="merge-pdf-concat")
    async def fake_concat(
        target_paths: list[str],
        output_path: str,
        keep_original: bool = False,
        connector: str = "",
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "concat",
                "paths": list(target_paths),
                "output": output_path,
                "keep_original": keep_original,
            },
        )
        if concat_result is not None:
            return concat_result
        start = 1
        inputs = []
        for path in target_paths:
            count = 2
            inputs.append({"path": path, "range": [start, start + count - 1]})
            start += count
        return {
            "output": output_path,
            "size": 123,
            "pages": start - 1,
            "inputs": inputs,
            "trashed": [],
            "original": None,
        }

    return [fake_info, fake_check, fake_concat]


PAIRS = ["/D/Teil 1.pdf", "/D/Teil 2.pdf", "/D/Teil 3.pdf"]


async def _run(
    temporal_env: Any,
    record_path: str,
    wf_input: PdfMergeInput,
    **fake_kwargs: Any,
) -> Any:
    fakes = _make_fakes(record_path, **fake_kwargs)
    async with create_test_worker(temporal_env, [PdfMergeWorkflow], activities=fakes):
        raw = await temporal_env.client.execute_workflow(
            PdfMergeWorkflow.run,
            wf_input,
            id=f"test-merge-{Path(record_path).stem}",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        return raw["result"] if isinstance(raw, dict) and "result" in raw else raw


async def test_merges_in_order_with_explicit_output(
    temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    info_inputs = [
        {"path": "/D/Teil 1.pdf", "pages": 2},
        {"path": "/D/Teil 2.pdf", "pages": 3},
        {"path": "/D/Teil 3.pdf", "pages": 2},
    ]
    concat_result = {
        "output": "/D/out.pdf",
        "size": 123,
        "pages": 7,
        "trashed": [],
        "original": None,
        "inputs": [
            {"path": p, "range": r}
            for p, r in zip(PAIRS, [[1, 2], [3, 5], [6, 7]], strict=True)
        ],
    }
    result = await _run(
        temporal_env,
        record_path,
        PdfMergeInput(target_paths=PAIRS, output_path="/D/out.pdf", apply_changes=True),
        info_inputs=info_inputs,
        folder_names=["AGENTS.md"],
        concat_result=concat_result,
    )
    assert result["actions"][0]["action"] == "merged"
    assert result["applied"] is True
    assert result["actions"][0]["output"] == "/D/out.pdf"
    assert result["actions"][0]["pages"] == 7
    assert [i["range"] for i in result["actions"][0]["inputs"]] == [
        [1, 2],
        [3, 5],
        [6, 7],
    ]
    calls = _read_calls(record_path)
    # merge order is exactly the target_paths order
    concat = next(c for c in calls if c["activity"] == "concat")
    assert concat["paths"] == PAIRS
    assert concat["output"] == "/D/out.pdf"


async def test_default_output_name_and_collision_suffix(
    temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    result = await _run(
        temporal_env,
        record_path,
        PdfMergeInput(target_paths=PAIRS, apply_changes=True),
        folder_names=["Teil 1_merged.pdf"],  # collision -> _2 suffix
    )
    assert result["actions"][0]["action"] == "merged"
    assert result["actions"][0]["output"] == "/D/Teil 1_merged_2.pdf"


async def test_dry_run_plans_without_writing(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    result = await _run(
        temporal_env,
        record_path,
        PdfMergeInput(target_paths=PAIRS, apply_changes=False),
        folder_names=[],
    )
    assert result["actions"][0]["action"] == "planned"
    assert result["applied"] is False
    assert result["actions"][0]["output"] == "/D/Teil 1_merged.pdf"
    assert result["actions"][0]["pages"] == 6
    assert [i["range"] for i in result["actions"][0]["inputs"]] == [
        [1, 2],
        [3, 4],
        [5, 6],
    ]
    # nothing was uploaded
    assert not [c for c in _read_calls(record_path) if c["activity"] == "concat"]


async def test_single_input_is_an_error_and_writes_nothing(
    temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    result = await _run(
        temporal_env,
        record_path,
        PdfMergeInput(target_paths=["/D/only.pdf"], apply_changes=True),
    )
    assert result["actions"][0]["action"] == "error"
    assert "at least 2" in result["error"]
    assert _read_calls(record_path) == []  # no activity ran at all


async def test_non_pdf_input_reports_per_input_error(
    temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    result = await _run(
        temporal_env,
        record_path,
        PdfMergeInput(target_paths=["/D/a.pdf", "/D/b.txt"], apply_changes=True),
    )
    assert result["actions"][0]["action"] == "error"
    assert result["actions"][0]["inputs"][1]["error"] == "not a PDF: /D/b.txt"
    assert _read_calls(record_path) == []


async def test_unreadable_input_writes_nothing(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    info_inputs = [
        {"path": "/D/Teil 1.pdf", "pages": 2},
        {"path": "/D/Teil 2.pdf", "error": "404 not found"},
    ]
    result = await _run(
        temporal_env,
        record_path,
        PdfMergeInput(target_paths=PAIRS[:2], apply_changes=True),
        info_inputs=info_inputs,
        folder_names=[],
    )
    assert result["actions"][0]["action"] == "error"
    assert result["actions"][0]["inputs"][1]["error"] == "404 not found"
    # all-or-nothing: no upload happened
    assert not [c for c in _read_calls(record_path) if c["activity"] == "concat"]


async def test_missing_parent_folder_is_an_error(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    result = await _run(
        temporal_env,
        record_path,
        PdfMergeInput(
            target_paths=PAIRS[:2],
            output_path="/NOPE/out.pdf",
            apply_changes=True,
        ),
        folder_exists=False,  # parent folder missing
    )
    assert result["actions"][0]["action"] == "error"
    assert "parent folder does not exist" in result["error"]
    assert not [c for c in _read_calls(record_path) if c["activity"] == "concat"]


def test_workflow_is_discovered() -> None:
    classes = workflows.discover_all_workflows_in_package("worker.workflows.pdf")
    names = [workflows.get_workflow_definition(c).name for c in classes]
    assert "pdf-merge" in names
