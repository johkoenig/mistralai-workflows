# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the pdf-split workflow: ranges, plan parsing/validation, AI modes, switches, and discovery."""

import json
from collections.abc import Callable, Coroutine
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from pypdf import PdfReader, PdfWriter
from temporalio.testing import WorkflowEnvironment
from worker.workflows.pdf.steps import pdf_split
from worker.workflows.pdf.steps.pdf_split import (
    PdfSplitInput,
    PdfSplitWorkflow,
    part_filename,
    resolve_plan,
)
from worker.workflows.util import pdf_ops

pytestmark = pytest.mark.integration

_ActivityFunc = Callable[..., Coroutine[Any, Any, dict[str, Any]]]


class TestPartRanges:
    def test_basic_splits(self) -> None:
        assert pdf_ops.part_ranges(8, [2, 4]) == [(1, 2), (3, 4), (5, 8)]
        assert pdf_ops.part_ranges(5, [3]) == [(1, 3), (4, 5)]
        assert pdf_ops.part_ranges(3, [1, 2]) == [(1, 1), (2, 2), (3, 3)]

    def test_invalid_inputs(self) -> None:
        for bad in ([], [4, 2], [2, 2], [0], [9]):
            with pytest.raises(ValueError):
                pdf_ops.part_ranges(9, bad)

    def test_cut_after_second_to_last_page_valid(self) -> None:
        # the last allowed cut is after page page_count - 1
        assert pdf_ops.part_ranges(9, [8]) == [(1, 8), (9, 9)]


class TestOriginalsDir:
    def test_originals_dir_layout(self) -> None:
        assert pdf_ops.originals_dir("/D", "pdf-split") == "/D/.originals/pdf-split"
        assert pdf_ops.originals_dir("/D/", "pdf-split") == "/D/.originals/pdf-split"
        assert pdf_ops.ORIGINALS_DIR_NAME == ".originals"


class TestFileConnectorSelection:
    def test_default_names_and_client(self) -> None:
        assert pdf_ops.FILE_CONNECTORS_NEXTCLOUD_MCP == ["nextcloud"]
        assert pdf_ops.DEFAULT_FILE_CONNECTOR == "nextcloud"
        assert pdf_ops.file_client("").connector_name == "nextcloud"
        assert pdf_ops.file_client("nextcloud").connector_name == "nextcloud"

    def test_unknown_connector_rejected(self) -> None:
        with pytest.raises(ValueError, match="bogus"):
            pdf_ops.file_client("bogus")

    def test_env_list_splitting_and_dedup(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(
            "FILE_CONNECTORS_NEXTCLOUD_MCP", " alpha; beta,gamma\talpha\n"
        )
        assert pdf_ops._file_connectors_nextcloud_mcp() == ["alpha", "beta", "gamma"]

    def test_unset_or_empty_env_yields_no_connectors(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("FILE_CONNECTORS_NEXTCLOUD_MCP", raising=False)
        assert pdf_ops._file_connectors_nextcloud_mcp() == []
        monkeypatch.setenv("FILE_CONNECTORS_NEXTCLOUD_MCP", " ,; \n")
        assert pdf_ops._file_connectors_nextcloud_mcp() == []

    def test_no_connectors_configured_error_names_variable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(pdf_ops, "file_connectors", {})
        monkeypatch.setattr(pdf_ops, "DEFAULT_FILE_CONNECTOR", "")
        with pytest.raises(ValueError, match="FILE_CONNECTORS_NEXTCLOUD_MCP"):
            pdf_ops.file_client("")

    async def test_run_rejects_unknown_connector(
        self,
        temporal_env: WorkflowEnvironment,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        record_path = str(tmp_path / "calls.jsonl")
        monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
        raw = await _run(
            temporal_env,
            record_path,
            PdfSplitInput(target_path="/D/Scan.pdf", connector="bogus"),
            plan={},
            split_result={},
        )
        assert raw["actions"][0]["action"] == "error"
        assert "bogus" in raw["error"]
        assert "nextcloud" in raw["error"]
        assert not Path(record_path).exists()

    async def test_connector_reaches_activities(
        self,
        temporal_env: WorkflowEnvironment,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        record_path = str(tmp_path / "calls.jsonl")
        monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
        split_result = {"action": "planned", "applied": False, "parts": []}
        raw = await _run(
            temporal_env,
            record_path,
            PdfSplitInput(
                target_path="/D/Scan.pdf",
                split_at=[2],
                titles=["A", "B"],
                apply_changes=False,
                connector="nextcloud",
            ),
            plan={},
            split_result=split_result,
        )
        assert raw["actions"][0] == {**split_result, "path": "/D/Scan.pdf"}
        assert raw["target"] == "/D/Scan.pdf"
        assert raw["kind"] == "file"
        calls = _read_calls(record_path)
        assert [c["activity"] for c in calls] == ["load", "split"]
        assert all(c["connector"] == "nextcloud" for c in calls)


def _blank_pdf(path: str, pages: int) -> None:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    with open(path, "wb") as handle:
        writer.write(handle)


def test_split_pdf_into_ranges(tmp_path: Path) -> None:
    source = str(tmp_path / "src.pdf")
    _blank_pdf(source, 5)
    out_paths = [str(tmp_path / n) for n in ("p1.pdf", "p2.pdf", "p3.pdf")]
    pdf_ops.split_pdf_into_ranges(source, [(1, 2), (3, 4), (5, 5)], out_paths)
    assert [len(PdfReader(p).pages) for p in out_paths] == [2, 2, 1]


class TestPartFilename:
    def test_titled_part_has_no_stem_prefix(self) -> None:
        assert part_filename("Sehr langer Originalstamm", 1, 3, 6, "DBV Michaela") == (
            "DBV Michaela.pdf"
        )

    def test_fallback_part_uses_pages_range(self) -> None:
        # page numbers zero-padded to 2 digits
        assert part_filename("Original", 2, 5, 12, None) == "Original_02-05.pdf"

    def test_fallback_pads_to_3_digits_for_100_plus_pages(self) -> None:
        assert part_filename("Original", 1, 42, 120, None) == "Original_001-042.pdf"

    def test_empty_title_falls_back_to_pages(self) -> None:
        assert part_filename("Original", 1, 1, 6, "  ") == "Original_01-01.pdf"


class TestParseSplitPlan:
    def test_auto_valid(self) -> None:
        plan = pdf_ops.parse_split_plan(
            '{"split_at": [2, 4], "titles": ["A", "B", "C"], "confidence": 0.9}', 6
        )
        assert plan == {
            "split_at": [2, 4],
            "titles": ["A", "B", "C"],
            "confidence": 0.9,
            "needs_input": False,
            "question": "",
        }

    def test_single_document_ok(self) -> None:
        plan = pdf_ops.parse_split_plan(
            '{"split_at": [], "titles": ["alles"], "confidence": 0.9}', 6
        )
        assert plan["needs_input"] is False and plan["titles"] == ["alles"]

    def test_invalid_cut_becomes_question(self) -> None:
        plan = pdf_ops.parse_split_plan(
            '{"split_at": [0], "titles": ["A"], "confidence": 0.9}', 6
        )
        assert plan["needs_input"] and "invalid" in plan["question"]

    def test_title_mismatch_auto_needs_input(self) -> None:
        plan = pdf_ops.parse_split_plan(
            '{"split_at": [2], "titles": ["A"], "confidence": 0.9}', 6
        )
        assert plan["needs_input"] and plan["titles"] == []

    def test_title_mismatch_manual_falls_back(self) -> None:
        plan = pdf_ops.parse_split_plan(
            '{"split_at": [9], "titles": [], "confidence": 0.5}',
            6,
            fixed_split_at=[2],
        )
        assert not plan["needs_input"]
        assert plan["titles"] == [] and plan["split_at"] == [2]

    def test_garbage_json(self) -> None:
        plan = pdf_ops.parse_split_plan("kein json", 6)
        assert plan["needs_input"]


class TestResolvePlan:
    def test_confident_split(self) -> None:
        kind, details = resolve_plan(
            {
                "split_at": [3],
                "titles": ["A", "B"],
                "confidence": 0.9,
                "needs_input": False,
                "question": "",
            }
        )
        assert kind == "split" and details == {"split_at": [3], "titles": ["A", "B"]}

    def test_low_confidence_clarification(self) -> None:
        kind, details = resolve_plan(
            {
                "split_at": [3],
                "titles": ["A"],
                "confidence": 0.5,
                "needs_input": False,
                "question": "",
            }
        )
        assert kind == "clarification" and details["confidence"] == 0.5

    def test_needs_input_clarification(self) -> None:
        kind, details = resolve_plan(
            {
                "split_at": [3],
                "titles": ["A", "B"],
                "confidence": 0.9,
                "needs_input": True,
                "question": "Wo genau?",
            }
        )
        assert kind == "clarification" and details["question"] == "Wo genau?"

    def test_no_split(self) -> None:
        kind, details = resolve_plan(
            {
                "split_at": [],
                "titles": ["alles"],
                "confidence": 0.9,
                "needs_input": False,
                "question": "",
            }
        )
        assert kind == "no_split" and details["titles"] == ["alles"]


def _write_calls(record_path: str, entry: dict[str, Any]) -> None:
    with open(record_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def _read_calls(record_path: str) -> list[dict[str, Any]]:
    text = Path(record_path).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def _unwrap_result(raw: Any) -> Any:
    """The test worker returns the workflow result in a result envelope."""
    return raw["result"] if isinstance(raw, dict) and "result" in raw else raw


def _fake_load(record_path: str, result: dict[str, Any]) -> _ActivityFunc:
    @workflows.activity(name="load-split-pages")
    async def fake_load(target_path: str, connector: str = "") -> dict[str, Any]:
        _write_calls(
            record_path,
            {"activity": "load", "path": target_path, "connector": connector},
        )
        return result

    return fake_load


def _fake_rules(record_path: str, rules: str) -> _ActivityFunc:
    @workflows.activity(name="load-naming-rules")
    async def fake_rules(folder: str, connector: str = "") -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "rules",
                "folder": folder,
                "rules": rules,
                "connector": connector,
            },
        )
        return {"rules": rules, "source": f"{folder}/AGENTS.md" if rules else None}

    return fake_rules


def _make_plan(record_path: str, result: dict[str, Any]) -> _ActivityFunc:
    @workflows.activity(name="plan-split")
    async def fake_plan(
        page_texts: list[str],
        page_count: int,
        fixed_split_at: list[int] | None,
        model: str,
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "plan",
                "texts": len(page_texts),
                "pages": page_count,
                "fixed": fixed_split_at,
                "model": model,
            },
        )
        return result

    return fake_plan


def _make_split(record_path: str, result: dict[str, Any]) -> _ActivityFunc:
    @workflows.activity(name="split-file")
    async def fake_split(
        target_path: str,
        split_at: list[int],
        titles: list[str] | None,
        apply_changes: bool,
        keep_original: bool = False,
        connector: str = "",
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "split",
                "path": target_path,
                "split_at": split_at,
                "titles": titles,
                "apply": apply_changes,
                "keep_original": keep_original,
                "connector": connector,
            },
        )
        return {
            "target": target_path,
            "kind": "file",
            "applied": bool(result.get("applied")),
            "actions": [{**result, "path": target_path}],
        }

    return fake_split


def _loaded(pages: list[str]) -> dict[str, Any]:
    return {
        "action": "loaded",
        "base_name": "Scan.pdf",
        "stem": "Scan",
        "parent": "/D",
        "pages": pages,
        "page_count": len(pages),
    }


def _fakes(
    record_path: str,
    *,
    plan: dict[str, Any],
    split_result: dict[str, Any],
    rules: str = "",
) -> list[Callable[..., Any]]:
    # no load-naming-rules fake anymore: nothing loads folder AGENTS.md (issue #99)
    return [
        _fake_load(record_path, _loaded(["a", "b", "c", "d", "e", "f"])),
        _make_plan(record_path, plan),
        _make_split(record_path, split_result),
    ]


CONFIDENT_PLAN = {
    "split_at": [2, 4],
    "titles": ["Erster", "Zweiter", "Dritter"],
    "confidence": 0.95,
    "needs_input": False,
    "question": "",
}


async def _run(
    temporal_env: WorkflowEnvironment,
    record_path: str,
    wf_input: PdfSplitInput,
    plan: dict[str, Any],
    split_result: dict[str, Any],
    rules: str = "",
) -> Any:
    async with create_test_worker(
        temporal_env,
        [PdfSplitWorkflow],
        activities=_fakes(
            record_path, plan=plan, split_result=split_result, rules=rules
        ),
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfSplitWorkflow.run,
            wf_input,
            id=f"test-split-{Path(record_path).stem}",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        return _unwrap_result(raw)


async def test_auto_mode_plans_and_splits(temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    split_result = {
        "target": "/D/Scan.pdf",
        "applied": True,
        "action": "split",
        "pages": 6,
        "parts": [],
        "original": "/D/.originals/pdf-split/Scan.pdf",
    }
    raw = await _run(
        temporal_env,
        record_path,
        PdfSplitInput(
            target_path="/D/Scan.pdf", apply_changes=True, keep_original=True
        ),
        CONFIDENT_PLAN,
        split_result,
        rules="maximal 40 Zeichen",
    )
    assert raw["actions"][0] == {**split_result, "path": "/D/Scan.pdf"}
    assert raw["target"] == "/D/Scan.pdf" and raw["kind"] == "file"
    calls = _read_calls(record_path)
    # no AGENTS.md load anywhere; the LLM plans split points only (no rules
    # argument exists anymore, issue #88/#100)
    assert [c["activity"] for c in calls] == ["load", "plan", "split"]
    assert calls[1]["fixed"] is None
    assert calls[1]["pages"] == 6
    assert calls[2]["split_at"] == [2, 4]
    assert calls[2]["titles"] is None  # plan titles discarded: deterministic names
    assert calls[2]["keep_original"] is True


async def test_no_naming_rules_anywhere(temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # issue #99/#88/#100: no AGENTS.md is loaded or passed; the plan runs on the
    # base prompt only and its titles are discarded (deterministic part names)
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    split_result = {
        "target": "/D/Scan.pdf",
        "applied": True,
        "action": "split",
        "pages": 6,
        "parts": [],
    }
    raw = await _run(
        temporal_env,
        record_path,
        PdfSplitInput(target_path="/D/Scan.pdf", apply_changes=True),
        CONFIDENT_PLAN,
        split_result,
    )
    assert raw["actions"][0] == {**split_result, "path": "/D/Scan.pdf"}
    assert raw["target"] == "/D/Scan.pdf" and raw["kind"] == "file"
    calls = _read_calls(record_path)
    assert [c["activity"] for c in calls] == ["load", "plan", "split"]
    assert calls[2]["titles"] is None


async def test_auto_mode_clarification_blocks(temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    plan = {
        "split_at": [3],
        "titles": [],
        "confidence": 0.4,
        "needs_input": True,
        "question": "Wo genau?",
    }
    raw = await _run(
        temporal_env,
        record_path,
        PdfSplitInput(target_path="/D/Scan.pdf"),
        plan,
        {},
    )
    assert raw["actions"][0]["action"] == "clarification"
    assert raw["actions"][0]["question"] == "Wo genau?"
    assert raw["applied"] is False
    assert raw["actions"][0]["mode"] == "auto"
    assert [c["activity"] for c in _read_calls(record_path)] == [
        "load",
        "plan",
    ]


async def test_auto_mode_no_split(temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    plan = {
        "split_at": [],
        "titles": ["alles"],
        "confidence": 0.9,
        "needs_input": False,
        "question": "",
    }
    raw = await _run(
        temporal_env,
        record_path,
        PdfSplitInput(target_path="/D/Scan.pdf"),
        plan,
        {},
    )
    assert raw["actions"][0]["action"] == "no_split"
    assert raw["actions"][0]["titles"] == ["alles"]
    assert raw["applied"] is False
    assert [c["activity"] for c in _read_calls(record_path)] == [
        "load",
        "plan",
    ]


async def test_auto_mode_discards_plan_titles(temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfSplitInput(target_path="/D/Scan.pdf"),
        CONFIDENT_PLAN,
        {"action": "split", "applied": True, "parts": []},
    )
    assert raw["actions"][0]["action"] == "split"
    assert _read_calls(record_path)[-1]["titles"] is None


async def test_plan_splits_false_without_split_at_errors(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    async with create_test_worker(
        temporal_env,
        [PdfSplitWorkflow],
        activities=_fakes(record_path, plan={}, split_result={}),
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfSplitWorkflow.run,
            PdfSplitInput(target_path="/D/Scan.pdf", plan_splits=False),
            id="test-split-noplanning",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
    raw = _unwrap_result(raw)
    assert raw["actions"][0]["action"] == "error"
    assert "split_at" in raw["error"]
    assert raw["applied"] is False
    assert [c["activity"] for c in _read_calls(record_path)] == ["load"]


async def test_manual_mode_deterministic_names_skip_plan(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # explicit split_at, no titles: no LLM call at all - the parts get
    # deterministic pages-based names (issue #99)
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfSplitInput(target_path="/D/Scan.pdf", split_at=[2], apply_changes=True),
        {"needs_input": True},
        {"action": "split", "applied": True, "parts": []},
    )
    assert raw["actions"][0]["action"] == "split"
    calls = _read_calls(record_path)
    assert [c["activity"] for c in calls] == ["load", "split"]
    assert calls[1]["split_at"] == [2]
    assert calls[1]["titles"] is None


async def test_manual_mode_without_titles_skips_plan(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfSplitInput(target_path="/D/Scan.pdf", split_at=[2]),
        {"needs_input": True},
        {"action": "split", "applied": True, "parts": []},
    )
    assert raw["actions"][0]["action"] == "split"
    calls = _read_calls(record_path)
    assert [c["activity"] for c in calls] == ["load", "split"]
    assert calls[1]["titles"] is None


async def test_manual_mode_explicit_titles_skip_rules_and_plan(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    split_result = {
        "target": "/D/Scan.pdf",
        "applied": True,
        "action": "split",
        "pages": 6,
        "parts": [],
        "original": "/D/.originals/pdf-split/Scan.pdf",
    }
    async with create_test_worker(
        temporal_env,
        [PdfSplitWorkflow],
        activities=[
            _fake_load(record_path, _loaded(["a"] * 6)),
            _fake_rules(record_path, "should not be loaded"),
            _make_plan(record_path, {"needs_input": True}),
            _make_split(record_path, split_result),
        ],
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfSplitWorkflow.run,
            PdfSplitInput(
                target_path="/D/Scan.pdf",
                split_at=[3],
                titles=["A", "B"],
                apply_changes=True,
                keep_original=True,
            ),
            id="test-split-manual-explicit",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
    raw = _unwrap_result(raw)
    assert raw["actions"][0] == {**split_result, "path": "/D/Scan.pdf"}
    assert raw["target"] == "/D/Scan.pdf" and raw["kind"] == "file"
    calls = _read_calls(record_path)
    assert [c["activity"] for c in calls] == ["load", "split"]
    assert calls[1]["titles"] == ["A", "B"]
    assert calls[1]["keep_original"] is True


async def test_manual_mode_unsure_naming_falls_back(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    plan = {
        "split_at": [9],
        "titles": [],
        "confidence": 0.5,
        "needs_input": True,
        "question": "?",
    }
    raw = await _run(
        temporal_env,
        record_path,
        PdfSplitInput(target_path="/D/Scan.pdf", split_at=[2]),
        plan,
        {"action": "split", "applied": True, "parts": []},
    )
    assert raw["actions"][0]["action"] == "split"
    assert _read_calls(record_path)[-1]["titles"] is None


async def test_rejects_non_pdf_target(temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    async with create_test_worker(
        temporal_env,
        [PdfSplitWorkflow],
        activities=_fakes(record_path, plan={}, split_result={}),
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfSplitWorkflow.run,
            PdfSplitInput(target_path="X_FOLDER/bild.jpg", split_at=[2]),
            id="test-split-nonpdf",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
    raw = _unwrap_result(raw)
    assert raw["actions"][0]["action"] == "error"
    assert "PDF" in raw["error"]
    assert not Path(record_path).exists()


async def test_default_keeps_original_in_place(temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Backup strategy (#60): default run splits in place, no .originals entry,
    # the split activity is called with keep_original=false.
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    split_result = {
        "target": "/D/Scan.pdf",
        "applied": True,
        "action": "split",
        "pages": 6,
        "parts": [],
        "original": None,
    }
    raw = await _run(
        temporal_env,
        record_path,
        PdfSplitInput(target_path="/D/Scan.pdf", split_at=[2], apply_changes=True),
        {"needs_input": True},
        split_result,
    )
    assert raw["actions"][0] == {**split_result, "path": "/D/Scan.pdf"}
    assert raw["target"] == "/D/Scan.pdf" and raw["kind"] == "file"
    assert raw["actions"][0].get("original") is None
    calls = _read_calls(record_path)
    assert calls[-1]["activity"] == "split"
    assert calls[-1]["keep_original"] is False


def test_workflow_is_discovered() -> None:
    classes = workflows.discover_all_workflows_in_package("worker.workflows.pdf")
    names = [workflows.get_workflow_definition(c).name for c in classes]
    assert "pdf-split" in names


def test_all_activities_present() -> None:
    assert pdf_split.HEARTBEAT_TIMEOUT is not None
    assert callable(pdf_split.load_pages)
    assert callable(pdf_split.split_file)
    assert callable(pdf_ops.pages_part_name)
    assert callable(pdf_split.resolve_plan)
    assert callable(pdf_split.part_filename)


class TestSplitAtDocumentation:
    def test_input_schema_documents_cut_after_semantics(self) -> None:
        prop = PdfSplitInput.model_json_schema()["properties"]["split_at"]
        description = prop.get("description", "")
        assert "AFTER" in description
        assert "1-2, 3-4, 5-8" in description

    def test_module_docstring_documents_cut_after_example(self) -> None:
        doc = pdf_split.__doc__ or ""
        assert "AFTER which to split" in doc
        assert "1-2, 3-4, 5-8" in doc
