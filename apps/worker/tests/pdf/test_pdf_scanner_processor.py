# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the pdf-scanner-processor orchestrator.

Pure helpers (scan_order, merged_scan_name, detect_front_back prefilter) and
full runs with faked I/O activities. The orchestrator calls the step workflows
as child workflows BY NAME (STEPS registry -> @workflow.define name), so the
tests register fake step classes under the real step names (pdf-ocr,
pdf-duplex-merge, pdf-split) in the test worker; the child executions then
run the fakes. The fakes derive everything from their (serialized) input, since
module-level monkeypatching is not visible inside the workflow sandbox.
"""

import asyncio
import inspect
import json
import re
import shutil
import uuid
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pydantic
import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from temporalio.testing import WorkflowEnvironment
from worker.workflows.pdf import pdf_scanner_processor
from worker.workflows.pdf.pdf_scanner_processor import (
    PdfScannerProcessorInput,
    PdfScannerProcessorWorkflow,
    list_scan_files,
)
from worker.workflows.pdf.steps.pdf_compress import PdfCompressInput
from worker.workflows.pdf.steps.pdf_duplex_merge import PdfDuplexMergeInput
from worker.workflows.pdf.steps.pdf_ocr import PdfOcrInput
from worker.workflows.pdf.steps.pdf_split import PdfSplitInput
from worker.workflows.pdf.steps.pdf_vision import PdfVisionInput
from worker.workflows.util import pdf_ops

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).parent / "fixtures"


@workflows.workflow.define(name="pdf-ocr")
class FakeOcrStep:
    @workflows.workflow.entrypoint
    async def run(self, input: PdfOcrInput) -> dict[str, Any]:
        # Returns per-file text metadata (like the real step with
        # with_pages_text=true), so the orchestrator needs no analyze download.
        # The scans come from the fake list-scan-files activity (module state is
        # not visible inside the workflow sandbox).
        listing = await list_scan_files(input.target_path, input.connector)
        actions = [
            {
                "path": s["path"],
                "pages": s["page_count"],
                "action": "skipped",
                "has_text": s["has_text"],
                "text": s["text"],
                "pages_text": [s["text"]],
                "ocr_quality": {
                    "confidence": 0.3 if s.get("low_confidence") else 0.95,
                    "low_confidence": bool(s.get("low_confidence", False)),
                },
            }
            for s in listing["scans"]
        ]
        return {
            "target": input.target_path,
            "kind": "folder",
            "applied": input.apply_changes,
            "languages": input.languages,
            "keep_original": input.keep_original,
            "actions": actions,
        }


@workflows.workflow.define(name="pdf-duplex-merge")
class FakeMergeStep:
    @workflows.workflow.entrypoint
    async def run(self, input: PdfDuplexMergeInput) -> dict[str, Any]:
        actions = []
        for index, pair in enumerate(input.pairs or []):
            front = str(pair.get("front", ""))
            title = str(pair.get("title") or "Merged")
            folder = front.rsplit("/", 1)[0] if "/" in front else ""
            actions.append(
                {
                    "index": index,
                    "path": front,
                    "front": front,
                    "back": pair.get("back"),
                    "action": "merged" if input.apply_changes else "planned",
                    "output": f"{folder}/{title}",
                }
            )
        return {
            "target": "pairs",
            "kind": "pairs",
            "applied": input.apply_changes,
            "keep_original": input.keep_original,
            "processed": len(actions),
            "actions": actions,
        }


@workflows.workflow.define(name="pdf-split")
class FakeSplitStep:
    @workflows.workflow.entrypoint
    async def run(self, input: PdfSplitInput) -> dict[str, Any]:
        # Only called with a CONFIRMED plan (explicit split_at + titles):
        # the orchestrator plans inline via the plan-split activity first.
        split_at = input.split_at or []
        # the real child names parts deterministically ("<stem>_XX-YY.pdf");
        # the orchestrator computes those paths itself and never reads them back
        titles = input.titles or [f"Teil {i + 1}" for i in range(len(split_at) + 1)]
        folder = input.target_path.rsplit("/", 1)[0] if "/" in input.target_path else ""
        parts = [
            {"output": f"{folder}/{title}.pdf", "count": i + 1}
            for i, title in enumerate(titles)
        ]
        action = "split" if input.apply_changes else "planned"
        return {
            "target": input.target_path,
            "kind": "file",
            "applied": input.apply_changes and bool(split_at),
            "actions": [
                {
                    "path": input.target_path,
                    "action": action,
                    "keep_original": input.keep_original,
                    "parts": parts,
                }
            ],
        }


@workflows.workflow.define(name="pdf-compress")
class FakeCompressStep:
    @workflows.workflow.entrypoint
    async def run(self, input: PdfCompressInput) -> dict[str, Any]:
        return {
            "target": input.target_path,
            "kind": "folder",
            "applied": input.apply_changes,
            "keep_original": input.keep_original,
            "quality": input.quality,
            "pdfa": input.pdfa,
            "actions": [],
        }


@workflows.workflow.define(name="pdf-vision")
class FakeVisionStep:
    @workflows.workflow.entrypoint
    async def run(self, input: PdfVisionInput) -> dict[str, Any]:
        name = input.target_path.rsplit("/", 1)[-1]
        return {
            "target": input.target_path,
            "applied": input.apply_changes,
            "actions": [
                {
                    "path": input.target_path,
                    "action": "vision_pass" if input.apply_changes else "planned",
                    "text": f"VISION TEXT fuer {name}",
                    "pages_text": {"1": f"VISION TEXT fuer {name}"},
                    "model": "mistral-small-latest",
                    "confidence": 0.9,
                    "low_confidence": False,
                }
            ],
        }


def _file(
    name: str,
    order: int,
    size: int = 1000,
    page_count: int = 1,
    text: str = "",
    has_text: bool = True,
    low_confidence: bool = False,
) -> dict[str, Any]:
    return {
        "name": name,
        "path": f"SCANNER_INBOX/{name}",
        "size": size,
        "etag": None,
        "order": order,
        "page_count": page_count,
        "has_text": has_text,
        "text": text,
        "low_confidence": low_confidence,
    }


class TestScanHelpers:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("Scan.pdf", -1),
            ("Scan0000.pdf", 0),
            ("Scan0012.pdf", 12),
            ("scan0001.PDF", 1),
            ("Scan123.pdf", None),
            ("Scan00001.pdf", None),
            ("Scanner.pdf", None),
            ("ScanMerged0007.pdf", None),
            ("Scan_merged_0007.pdf", None),
            ("2026-11-09 Rechnung.pdf", None),
        ],
    )
    def test_scan_order(self, name: str, expected: int | None) -> None:
        assert pdf_ops.scan_order(name) == expected

    def test_merged_scan_name_uses_larger_scan_number(self) -> None:
        assert pdf_ops.merged_scan_name([-1, 7]) == "Scan_merged_0007.pdf"
        assert pdf_ops.merged_scan_name([3, 4]) == "Scan_merged_0004.pdf"
        # merged intermediates are not picked up as scans on later runs
        assert pdf_ops.scan_order(pdf_ops.merged_scan_name([-1, 7])) is None


class TestUnwrapChildResult:
    def test_plain_dict_passes_through(self) -> None:
        assert (
            pdf_scanner_processor.unwrap_child_result({"actions": []})
            == {"actions": []}
        )

    def test_result_wrapper_is_unwrapped(self) -> None:
        assert (
            pdf_scanner_processor.unwrap_child_result({"result": {"actions": []}})
            == {"actions": []}
        )

    def test_dict_with_other_keys_is_not_unwrapped(self) -> None:
        raw = {"result": 1, "other": 2}
        assert pdf_scanner_processor.unwrap_child_result(raw) is raw

    @pytest.mark.parametrize("raw", [[], "text", None, 42, {"result": "not a dict"}])
    def test_non_dict_result_raises(self, raw: Any) -> None:
        with pytest.raises(TypeError, match="must be a dict"):
            pdf_scanner_processor.unwrap_child_result(raw)


class TestDetectFrontBack:
    def test_consecutive_candidates_pair_despite_different_content(self) -> None:
        # Name/content-independent: the back page of a letter can look totally
        # different (only remaining text + signature) - the LLM check decides.
        files = [
            _file(
                "Scan0000.pdf",
                0,
                size=1000,
                page_count=2,
                text="Briefkopf Datum 18.11.2026 Rechnungsnummer 4711",
            ),
            _file(
                "Scan0001.pdf",
                1,
                size=1100,
                page_count=2,
                text="mit freundlichen Gruessen Unterschrift Praxis",
            ),
        ]
        pairs = pdf_ops.detect_front_back(files)
        assert len(pairs) == 1
        assert pairs[0][0]["name"] == "Scan0000.pdf"
        assert pairs[0][1]["name"] == "Scan0001.pdf"

    def test_different_page_count_not_paired(self) -> None:
        files = [
            _file("Scan0000.pdf", 0, size=1000, page_count=1, text="aaa bbb ccc"),
            _file("Scan0001.pdf", 1, size=1000, page_count=2, text="aaa bbb ccc"),
        ]
        assert pdf_ops.detect_front_back(files) == []

    def test_size_out_of_range_not_paired(self) -> None:
        files = [
            _file("Scan0000.pdf", 0, size=100, page_count=2, text="gleicher Inhalt"),
            _file("Scan0001.pdf", 1, size=10000, page_count=2, text="gleicher Inhalt"),
        ]
        assert pdf_ops.detect_front_back(files) == []

    def test_missing_text_layer_not_paired(self) -> None:
        files = [
            _file(
                "Scan0000.pdf", 0, size=1000, page_count=2, text="aaa", has_text=False
            ),
            _file("Scan0001.pdf", 1, size=1000, page_count=2, text="bbb"),
        ]
        assert pdf_ops.detect_front_back(files) == []

    def test_third_file_not_consumed_by_earlier_pair(self) -> None:
        files = [
            _file(
                "Scan0000.pdf", 0, size=1000, page_count=1, text="gemeinsamer Briefkopf"
            ),
            _file(
                "Scan0001.pdf", 1, size=1000, page_count=1, text="gemeinsamer Briefkopf"
            ),
            _file("Scan0002.pdf", 2, size=5000, page_count=3, text="anderer Inhalt"),
        ]
        pairs = pdf_ops.detect_front_back(files)
        assert len(pairs) == 1
        assert pairs[0][1]["name"] == "Scan0001.pdf"


def _write_calls(record_path: str, entry: dict[str, Any]) -> None:
    with open(record_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def _make_fakes(
    record_path: str,
    scans: list[dict[str, Any]],
    naming_by_marker: dict[str, dict[str, Any]],
    front_back: dict[str, Any],
    file_targets: dict[str, dict[str, Any]] | None = None,
    folders: tuple[str, ...] = ("SCANNER_INBOX",),
) -> list[Callable[..., Any]]:
    file_targets = file_targets or {}

    @workflows.activity(name="list-scan-files")
    async def fake_list(folder_path: str, connector: str = "") -> dict[str, Any]:
        # a file target lists only its own entry, a folder target all scans
        selected = (
            [s for s in scans if s["path"] == folder_path]
            if folder_path.lower().endswith(".pdf")
            else scans
        )
        return {
            "folder": folder_path,
            "scans": selected,
            "existing_names": ["AGENTS.md"] + [s["name"] for s in selected],
        }

    @workflows.activity(name="probe-target")
    async def fake_probe(target: str, connector: str = "") -> dict[str, Any]:
        _write_calls(record_path, {"activity": "probe", "target": target})
        if target in file_targets:
            return file_targets[target]
        if target in folders:
            return {
                "target": target,
                "kind": "folder",
                "path": target,
                "existing_names": ["AGENTS.md"] + [s["name"] for s in scans],
            }
        return {
            "target": target,
            "kind": "error",
            "error": f"target {target!r} does not exist",
        }

    @workflows.activity(name="analyze-scan-file")
    async def fake_analyze(
        entry: dict[str, Any], connector: str = ""
    ) -> dict[str, Any]:
        _write_calls(record_path, {"activity": "analyze", "path": entry["path"]})
        return entry

    @workflows.activity(name="name-document")
    async def fake_name(
        text: str, model: str, naming_rules: str = ""
    ) -> dict[str, Any]:
        # must never be called anymore (deterministic naming, issue #88)
        _write_calls(record_path, {"activity": "name-document", "rules": naming_rules})
        for marker, naming in naming_by_marker.items():
            if marker in text:
                return naming
        return {"date": None, "title": "", "confidence": 0.0}

    @workflows.activity(name="plan-split")
    async def fake_plan_split(
        page_texts: list[str],
        page_count: int,
        fixed_split_at: list[int] | None,
        model: str,
    ) -> dict[str, Any]:
        joined = "\n".join(page_texts or [])
        if fixed_split_at is not None:
            return {
                "split_at": fixed_split_at,
                "titles": [f"Titel {i + 1}" for i in range(len(fixed_split_at) + 1)],
                "confidence": 0.9,
                "needs_input": False,
                "question": "",
            }
        if "SPLITME" in joined:
            return {
                "split_at": [1],
                "titles": ["Teil A", "Teil B"],
                "confidence": 0.9,
                "needs_input": False,
                "question": "",
            }
        return {
            "split_at": [],
            "titles": ["Ganzes Dokument"],
            "confidence": 0.9,
            "needs_input": False,
            "question": "",
        }

    @workflows.activity(name="front-back-check")
    async def fake_front_back(
        front_text: str, back_text: str, model: str
    ) -> dict[str, Any]:
        _write_calls(record_path, {"activity": "front-back-check"})
        return front_back

    @workflows.activity(name="load-naming-rules")
    async def fake_rules(folder: str, connector: str = "") -> dict[str, Any]:
        # must never be called anymore by the orchestrator (issue #88)
        _write_calls(record_path, {"activity": "rules", "folder": folder})
        return {"rules": "FAKE_RULES", "source": "AGENTS.md"}

    @workflows.activity(name="backup-scan-file")
    async def fake_backup(from_path: str, connector: str = "") -> dict[str, Any]:
        parent = from_path.rsplit("/", 1)[0] if "/" in from_path else ""
        backup = (
            f"{parent}/.originals/pdf-scanner-processor/{from_path.rsplit('/', 1)[-1]}"
        )
        _write_calls(
            record_path, {"activity": "backup", "from": from_path, "backup": backup}
        )
        return {"from": from_path, "backup": backup}

    @workflows.activity(name="rename-scan-file")
    async def fake_rename(
        from_path: str, to_path: str, connector: str = ""
    ) -> dict[str, Any]:
        _write_calls(
            record_path, {"activity": "rename", "from": from_path, "to": to_path}
        )
        return {"from": from_path, "to": to_path}

    return [
        fake_list,
        fake_probe,
        fake_analyze,
        fake_name,
        fake_plan_split,
        fake_front_back,
        fake_rules,
        fake_backup,
        fake_rename,
    ]


async def _run_processor(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    scans: list[dict[str, Any]],
    naming_by_marker: dict[str, dict[str, Any]],
    front_back: dict[str, Any],
    apply_changes: bool = True,
    file_targets: dict[str, dict[str, Any]] | None = None,
    folders: tuple[str, ...] = ("SCANNER_INBOX",),
    **input_kwargs: Any,
) -> tuple[Any, list[dict[str, Any]]]:
    record_path = str(tmp_path / "calls.jsonl")
    fakes = _make_fakes(
        record_path, scans, naming_by_marker, front_back, file_targets, folders
    )
    target_path = input_kwargs.pop("target_path", "SCANNER_INBOX")
    input_kwargs.setdefault("apply_changes", apply_changes)
    input_kwargs.setdefault("keep_original", True)
    async with create_test_worker(
        temporal_env,
        [
            PdfScannerProcessorWorkflow,
            FakeOcrStep,
            FakeMergeStep,
            FakeSplitStep,
            FakeVisionStep,
            FakeCompressStep,
        ],
        activities=fakes,
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfScannerProcessorWorkflow.run,
            PdfScannerProcessorInput(target_path=target_path, **input_kwargs),
            id=f"test-processor-{uuid.uuid4().hex[:8]}",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=120),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw
    record = Path(record_path)
    calls = (
        [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]
        if record.exists()
        else []
    )
    return result, calls


def _by_step(result: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for action in result["actions"]:
        grouped.setdefault(action["step"], []).append(action)
    return grouped


PAIR_FRONT = "PAIR Briefkopf Beispielpraxis Datum 18.11.2026 Rechnungsnummer 4711"
PAIR_BACK = "PAIR Rueckseite mit freundlichen Gruessen und Unterschrift"
SINGLE = "SINGLE ganz anderes Dokument ohne Datum"
SPLITTABLE = "SPLITTABLE Dokument mit SPLITME Marker fuer zwei Teile"

NAMING = {
    "PAIR": {
        "date": "2026-11-18",
        "title": "Rechnung Beispielpraxis",
        "confidence": 0.9,
    },
    "SINGLE": {"date": "2026-11-19", "title": "Brief Praxis", "confidence": 0.9},
}
FRONT_BACK_YES = {
    "is_front_back": True,
    "confidence": 0.9,
    "reason": "gleiche Rechnungsnummer",
}
FRONT_BACK_NO = {
    "is_front_back": False,
    "confidence": 0.95,
    "reason": "unterschiedliche Dokumente",
}


async def test_pair_merged_then_split_before_naming(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    scans = [
        _file("Scan.pdf", -1, size=1000, page_count=2, text=PAIR_FRONT),
        _file("Scan0007.pdf", 7, size=1100, page_count=2, text=PAIR_BACK),
        _file("Scan0009.pdf", 9, size=900, page_count=2, text=SPLITTABLE),
    ]
    result, calls = await _run_processor(
        temporal_env, tmp_path, scans, NAMING, FRONT_BACK_YES
    )
    assert result["applied"] is True
    by_step = _by_step(result)

    # raw scans parked under the orchestrator's own .originals subfolder
    backups = [c for c in calls if c["activity"] == "backup"]
    assert {c["from"] for c in backups} == {
        "SCANNER_INBOX/Scan.pdf",
        "SCANNER_INBOX/Scan0007.pdf",
        "SCANNER_INBOX/Scan0009.pdf",
    }
    assert all(
        c["backup"].startswith("SCANNER_INBOX/.originals/pdf-scanner-processor/")
        for c in backups
    )

    # OCR step ran on the whole folder
    assert by_step["ocr"][0]["result"]["target"] == "SCANNER_INBOX"

    # front/back accepted for the pair (N = larger scan number = 7)
    pair_actions = [a for a in by_step["front-back"] if a["action"] == "pair"]
    assert len(pair_actions) == 1
    assert pair_actions[0]["files"] == ["Scan.pdf", "Scan0007.pdf"]
    merge = by_step["merge"][0]
    assert merge["files"] == ["Scan.pdf", "Scan0007.pdf"]
    assert merge["action"] == "merged"
    assert merge["output"] == "SCANNER_INBOX/Scan_merged_0007.pdf"

    # no second download: text metadata comes from the pdf-ocr result
    assert not [c for c in calls if c["activity"] == "analyze"]

    # split planned inline per unit BEFORE naming, on the original paths; the
    # pdf-split child runs only for the confirmed split (Scan0009, SPLITME)
    splits = {s["target"]: s["action"] for s in by_step["split"]}
    assert splits == {
        "SCANNER_INBOX/Scan_merged_0007.pdf": "no_split",
        "SCANNER_INBOX/Scan0009.pdf": "split",
    }
    split_plans = {s["target"]: s["plan"]["split_at"] for s in by_step["split"]}
    assert split_plans["SCANNER_INBOX/Scan0009.pdf"] == [1]
    steps_in_order = [a["step"] for a in result["actions"]]
    assert steps_in_order.index("split") < steps_in_order.index("name")

    # naming is deterministic now: original name + "_processed" suffix, merged
    # pair gets "_merged_processed"; split parts get processed names too.
    # No LLM naming and no AGENTS.md load anywhere (issue #88).
    renames = {c["from"]: c["to"] for c in calls if c["activity"] == "rename"}
    assert renames == {
        "SCANNER_INBOX/Scan_merged_0007.pdf": "SCANNER_INBOX/Scan_merged_processed.pdf",
        "SCANNER_INBOX/Scan0009_01-01.pdf": "SCANNER_INBOX/Scan0009_processed.pdf",
        "SCANNER_INBOX/Scan0009_02-02.pdf": "SCANNER_INBOX/Scan0009_processed_2.pdf",
    }
    name_actions: dict[tuple[Any, ...], Any] = {}
    for a in by_step["name"]:
        from_field = a.get("from")
        keys = (
            tuple(from_field)
            if isinstance(from_field, list)
            else (a.get("path") or a.get("from"),)
        )
        name_actions[keys] = a["action"]
    assert name_actions == {
        ("SCANNER_INBOX/Scan_merged_0007.pdf",): "renamed",
        (
            "SCANNER_INBOX/Scan0009_01-01.pdf",
            "SCANNER_INBOX/Scan0009_02-02.pdf",
        ): "renamed_parts",
    }
    assert not [c for c in calls if c["activity"] == "name-document"]
    assert not [c for c in calls if c["activity"] == "rules"]


async def test_default_keep_original_false_parks_no_backup(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    # #222: the orchestrator backs up raw scans only on the explicit opt-in
    scans = [_file("Scan0005.pdf", 5, size=900, page_count=1, text=SINGLE)]
    result, calls = await _run_processor(
        temporal_env,
        tmp_path,
        scans,
        NAMING,
        FRONT_BACK_NO,
        keep_original=False,
    )
    assert result["applied"] is True
    assert not [c for c in calls if c["activity"] == "backup"]
    # naming still ran
    assert _by_step(result)["name"][0]["action"] == "renamed"


async def test_dry_run_writes_nothing(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    scans = [
        _file("Scan0001.pdf", 1, size=1000, page_count=2, text=PAIR_FRONT),
        _file("Scan0002.pdf", 2, size=1100, page_count=2, text=PAIR_BACK),
    ]
    result, calls = await _run_processor(
        temporal_env, tmp_path, scans, NAMING, FRONT_BACK_YES, apply_changes=False
    )
    assert result["applied"] is False
    assert not [c for c in calls if c["activity"] in ("backup", "rename")]
    by_step = _by_step(result)
    assert by_step["ocr"][0]["result"]["applied"] is False
    assert by_step["merge"][0]["action"] == "planned"
    assert by_step["merge"][0]["output"] == "SCANNER_INBOX/Scan_merged_0002.pdf"
    name_actions = by_step["name"]
    assert len(name_actions) == 1
    assert name_actions[0]["action"] == "planned"
    assert name_actions[0]["to"] == "SCANNER_INBOX/Scan0001_merged_processed.pdf"
    # split planned inline from the pair's texts (no SPLITME -> no_split);
    # in a dry run no split child is spawned at all
    assert {s["action"] for s in by_step["split"]} == {"no_split"}
    assert all("result" not in s for s in by_step["split"])


async def test_llm_rejects_pair_then_both_named_as_singles(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    scans = [
        _file("Scan0001.pdf", 1, size=1000, page_count=2, text=PAIR_FRONT),
        _file("Scan0002.pdf", 2, size=1100, page_count=2, text=PAIR_BACK),
    ]
    result, calls = await _run_processor(
        temporal_env, tmp_path, scans, NAMING, FRONT_BACK_NO
    )
    by_step = _by_step(result)
    assert "merge" not in by_step
    assert by_step["front-back"][0]["action"] == "no_pair"
    renames = {c["from"]: c["to"] for c in calls if c["activity"] == "rename"}
    assert renames == {
        "SCANNER_INBOX/Scan0001.pdf": "SCANNER_INBOX/Scan0001_processed.pdf",
        "SCANNER_INBOX/Scan0002.pdf": "SCANNER_INBOX/Scan0002_processed.pdf",
    }


async def test_naming_is_deterministic_processed_suffix(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    # no LLM naming anymore: whatever the text looks like, the file keeps its
    # original name and only gets the "_processed" suffix (issue #88)
    scans = [_file("Scan0005.pdf", 5, size=900, page_count=1, text=SINGLE)]
    naming = {"SINGLE": {"date": None, "title": "", "confidence": 0.4}}
    result, calls = await _run_processor(
        temporal_env, tmp_path, scans, naming, FRONT_BACK_NO
    )
    by_step = _by_step(result)
    name_action = by_step["name"][0]
    assert name_action["action"] == "renamed"
    assert name_action["from"] == "SCANNER_INBOX/Scan0005.pdf"
    assert name_action["to"] == "SCANNER_INBOX/Scan0005_processed.pdf"
    assert [c for c in calls if c["activity"] == "rename"] == [
        {
            "activity": "rename",
            "from": "SCANNER_INBOX/Scan0005.pdf",
            "to": "SCANNER_INBOX/Scan0005_processed.pdf",
        }
    ]
    assert not [c for c in calls if c["activity"] == "name-document"]
    assert not [c for c in calls if c["activity"] == "rules"]
    # split still ran on the file
    assert by_step["split"][0]["target"] == "SCANNER_INBOX/Scan0005.pdf"


async def test_merge_front_back_disabled_skips_detection(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    scans = [
        _file("Scan0001.pdf", 1, size=1000, page_count=2, text=PAIR_FRONT),
        _file("Scan0002.pdf", 2, size=1100, page_count=2, text=PAIR_BACK),
    ]
    result, calls = await _run_processor(
        temporal_env,
        tmp_path,
        scans,
        NAMING,
        FRONT_BACK_YES,
        merge_front_back=False,
    )
    by_step = _by_step(result)
    assert "front-back" not in by_step
    assert "merge" not in by_step
    assert not [c for c in calls if c["activity"] == "front-back-check"]
    assert len(by_step["name"]) == 2


async def test_missing_target_returns_error(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    result, _ = await _run_processor(
        temporal_env, tmp_path, [], {}, FRONT_BACK_NO, target_path=""
    )
    assert "target_path missing" in result["error"]
    assert result["actions"] == []


def test_target_path_is_a_required_start_input() -> None:
    # AI: Mistral Vibe
    # intentionally empty kwargs: the constructor must reject the missing
    # required target_path with a ValidationError
    kwargs: dict[str, Any] = {}
    with pytest.raises(pydantic.ValidationError):
        PdfScannerProcessorInput(**kwargs)


async def test_unknown_connector_returns_error(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    result, _ = await _run_processor(
        temporal_env, tmp_path, [], {}, FRONT_BACK_NO, connector="bogus"
    )
    assert "unknown connector" in result["error"]


async def test_no_scans_reports_note(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    result, _ = await _run_processor(temporal_env, tmp_path, [], {}, FRONT_BACK_NO)
    assert result["note"] == "no processable scan targets found"
    assert result["actions"] == []


def test_all_eight_workflows_are_discovered() -> None:
    classes = workflows.discover_all_workflows_in_package("worker.workflows.pdf")
    names = {workflows.get_workflow_definition(c).name for c in classes}
    assert names == {
        "pdf-ocr",
        "pdf-split",
        "pdf-duplex-merge",
        "pdf-vision",
        "pdf-merge",
        "pdf-compress",
        "pdf-resize",
        "pdf-rotate",
        "pdf-scanner-processor",
    }


def test_step_registry_points_at_the_step_workflows() -> None:
    assert pdf_scanner_processor.STEPS["ocr"].__name__ == "PdfOcrWorkflow"
    assert pdf_scanner_processor.STEPS["merge"].__name__ == "PdfDuplexMergeWorkflow"
    assert pdf_scanner_processor.STEPS["split"].__name__ == "PdfSplitWorkflow"
    assert pdf_scanner_processor.STEPS["vision"].__name__ == "PdfVisionWorkflow"
    assert pdf_scanner_processor.STEPS["compress"].__name__ == "PdfCompressWorkflow"
    names = {
        workflows.get_workflow_definition(cls).name
        for cls in pdf_scanner_processor.STEPS.values()
    }
    assert names == {
        "pdf-ocr",
        "pdf-duplex-merge",
        "pdf-split",
        "pdf-vision",
        "pdf-compress",
    }


async def test_orchestrator_passes_ocr_languages_but_never_naming_rules(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
) -> None:
    # ocr_languages reaches the pdf-ocr child; naming rules are NOT passed or
    # loaded anywhere anymore (issue #88 - folder AGENTS.md must never reach a prompt)
    scans = [_file("Scan0001.pdf", 1, size=1000, page_count=2, text=SPLITTABLE)]
    result, calls = await _run_processor(
        temporal_env, tmp_path, scans, NAMING, FRONT_BACK_NO, ocr_languages="deu"
    )
    by_step = _by_step(result)
    assert by_step["ocr"][0]["result"]["languages"] == "deu"
    split = by_step["split"][0]
    assert split["action"] == "split"  # SPLITTABLE -> confirmed, child spawned
    assert "naming_rules_seen" not in split["result"]  # field removed (issue #99)
    merge = by_step.get("merge")
    assert merge is None or all("naming_rules_seen" not in a for a in merge)
    assert not [c for c in calls if c["activity"] == "rules"]
    assert not [c for c in calls if c["activity"] == "name-document"]


async def test_low_confidence_scan_is_routed_through_vision(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    # G: a scan flagged low_confidence by the OCR quality heuristic goes through
    # the pdf-vision child (step 2.5); naming afterwards is deterministic and
    # does not depend on the (vision) text at all.
    scans = [
        _file(
            "Scan0001.pdf", 1, size=1000, page_count=2, text=SINGLE, low_confidence=True
        )
    ]
    result, calls = await _run_processor(
        temporal_env, tmp_path, scans, NAMING, FRONT_BACK_NO
    )
    by_step = _by_step(result)
    assert "vision" in by_step
    vision = by_step["vision"][0]
    assert vision["target"] == "SCANNER_INBOX/Scan0001.pdf"
    assert vision["action"] == "vision_pass"
    steps_in_order = [a["step"] for a in result["actions"]]
    assert steps_in_order.index("vision") < steps_in_order.index("name")
    assert by_step["name"][0]["action"] == "renamed"
    assert by_step["name"][0]["to"] == "SCANNER_INBOX/Scan0001_processed.pdf"
    assert [c["to"] for c in calls if c["activity"] == "rename"] == [
        "SCANNER_INBOX/Scan0001_processed.pdf"
    ]
    assert not [c for c in calls if c["activity"] == "name-document"]


async def test_vision_fallback_disabled_skips_step(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    scans = [
        _file(
            "Scan0001.pdf", 1, size=1000, page_count=1, text=SINGLE, low_confidence=True
        )
    ]
    result, _ = await _run_processor(
        temporal_env, tmp_path, scans, NAMING, FRONT_BACK_NO, vision_fallback=False
    )
    by_step = _by_step(result)
    assert "vision" not in by_step
    # without vision override the SINGLE marker names the file as usual
    assert by_step["name"][0]["action"] == "renamed"


async def test_orchestrator_passes_keep_original_false_to_all_children(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
) -> None:
    # Backup strategy (#60): the orchestrator itself parks the raw scans under
    # .originals/pdf-scanner-processor/ (step 1), so every child call carries
    # keep_original=false explicitly - no child backs up again.
    scans = [
        _file("Scan.pdf", -1, size=1000, page_count=2, text=PAIR_FRONT),
        _file("Scan0007.pdf", 7, size=1100, page_count=2, text=PAIR_BACK),
        _file("Scan0009.pdf", 9, size=900, page_count=2, text=SPLITTABLE),
    ]
    result, calls = await _run_processor(
        temporal_env, tmp_path, scans, NAMING, FRONT_BACK_YES
    )
    by_step = _by_step(result)
    # raw-scan backup is the orchestrator's own and stays automatic
    backups = [c for c in calls if c["activity"] == "backup"]
    assert len(backups) == 3
    assert all(
        c["backup"].startswith("SCANNER_INBOX/.originals/pdf-scanner-processor/")
        for c in backups
    )
    # every child call received keep_original=false
    assert by_step["ocr"][0]["result"]["keep_original"] is False
    assert by_step["compress"][0]["result"]["keep_original"] is False
    assert by_step["merge"][0]["keep_original"] is False
    split_child = next(s for s in by_step["split"] if s["action"] == "split")
    assert split_child["result"]["actions"][0]["keep_original"] is False


def test_orchestrator_child_inputs_pass_keep_original_explicitly() -> None:
    # Source-level guard: no child call may rely on the step defaults - each
    # PdfOcrInput/PdfDuplexMergeInput/PdfSplitInput construction in the
    # orchestrator passes keep_original= explicitly.
    src = inspect.getsource(pdf_scanner_processor.PdfScannerProcessorWorkflow.run)
    for ctor in (
        "PdfOcrInput(",
        "PdfDuplexMergeInput(",
        "PdfSplitInput(",
        "PdfCompressInput(",
    ):
        assert src.count(ctor) >= 1, ctor
        for match in re.finditer(re.escape(ctor), src):
            start = match.end()
            depth = 1
            i = start
            while depth > 0:
                if src[i] == "(":
                    depth += 1
                elif src[i] == ")":
                    depth -= 1
                i += 1
            call = src[match.start() : i]
            assert "keep_original=" in call, f"{ctor} without explicit keep_original"


async def test_compress_step_runs_after_ocr_before_vision(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    # #59: step 2.5 compresses the folder right after OCR (step 2) and before
    # the vision fallback (step 2.6), with keep_original=false passed
    # explicitly; compress=false skips the step entirely.
    scans = [
        _file(
            "Scan0001.pdf", 1, size=1000, page_count=2, text=SINGLE, low_confidence=True
        )
    ]
    result, _ = await _run_processor(
        temporal_env, tmp_path, scans, NAMING, FRONT_BACK_NO
    )
    by_step = _by_step(result)
    assert "compress" in by_step
    assert by_step["compress"][0]["result"]["target"] == "SCANNER_INBOX"
    assert by_step["compress"][0]["result"]["keep_original"] is False
    steps_in_order = [a["step"] for a in result["actions"]]
    assert steps_in_order.index("ocr") < steps_in_order.index("compress")
    assert steps_in_order.index("compress") < steps_in_order.index("vision")

    result2, _ = await _run_processor(
        temporal_env, tmp_path, scans, NAMING, FRONT_BACK_NO, compress=False
    )
    assert "compress" not in _by_step(result2)
    # vision fallback still runs when compress is off
    assert "vision" in _by_step(result2)


def _scan_file(
    path: str,
    order: int,
    size: int = 1000,
    page_count: int = 1,
    text: str = "",
    has_text: bool = True,
) -> dict[str, Any]:
    return {
        "name": path.rsplit("/", 1)[-1],
        "path": path,
        "size": size,
        "etag": None,
        "order": order,
        "page_count": page_count,
        "has_text": has_text,
        "text": text,
    }


def _file_target(path: str) -> dict[str, Any]:
    name = path.rsplit("/", 1)[-1]
    return {
        "target": path,
        "kind": "file",
        "path": path,
        "name": name,
        "size": 1000,
        "etag": None,
        "existing_names": [name],
    }


class TestSingleTarget:
    def test_target_path_is_one_file_or_folder_not_a_list(self) -> None:
        # #223: no "|"-separated multi-file list anymore; a pipe is now just a
        # (non-existent) path character and fails as a clean target error
        assert "target_path" in PdfScannerProcessorInput.model_fields


async def test_single_file_target_full_pipeline(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    scans = [_scan_file("DOCS/brief.pdf", 0, size=900, page_count=1, text=SINGLE)]
    targets = {"DOCS/brief.pdf": _file_target("DOCS/brief.pdf")}
    result, calls = await _run_processor(
        temporal_env,
        tmp_path,
        scans,
        NAMING,
        FRONT_BACK_NO,
        file_targets=targets,
        folders=(),
        target_path="DOCS/brief.pdf",
    )
    assert result["applied"] is True
    by_step = _by_step(result)
    # OCR and compress ran on the single file, not on a folder
    assert by_step["ocr"][0]["result"]["target"] == "DOCS/brief.pdf"
    assert by_step["compress"][0]["result"]["target"] == "DOCS/brief.pdf"
    # no name filter: the file does not match Scan*.pdf and is processed anyway
    backups = [c for c in calls if c["activity"] == "backup"]
    assert backups == [
        {
            "activity": "backup",
            "from": "DOCS/brief.pdf",
            "backup": "DOCS/.originals/pdf-scanner-processor/brief.pdf",
        }
    ]
    renames = {c["from"]: c["to"] for c in calls if c["activity"] == "rename"}
    assert renames == {"DOCS/brief.pdf": "DOCS/brief_processed.pdf"}


async def test_dry_run_plans_file_target_without_writing(temporal_env: WorkflowEnvironment, tmp_path: Path) -> None:
    scans = [_scan_file("DOCS/brief.pdf", 0, size=900, page_count=1, text=SINGLE)]
    targets = {"DOCS/brief.pdf": _file_target("DOCS/brief.pdf")}
    result, calls = await _run_processor(
        temporal_env,
        tmp_path,
        scans,
        NAMING,
        FRONT_BACK_NO,
        apply_changes=False,
        file_targets=targets,
        folders=(),
        target_path="DOCS/brief.pdf",
    )
    assert result["applied"] is False
    assert not [c for c in calls if c["activity"] in ("backup", "rename")]
    name_actions = _by_step(result)["name"]
    assert name_actions[0]["action"] == "planned"
    assert name_actions[0]["to"] == "DOCS/brief_processed.pdf"


def test_analyze_confines_traversal_names_to_workdir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A connector-listed name with path segments must not escape the workdir (#236)."""
    from worker.workflows.util import ocr as ocr_util

    dests: list[str] = []

    async def fake_nc_call(nc: Any, tool: str, arguments: dict[str, Any]) -> Any:
        if tool == "files_checkout":
            return {"download_url": "https://files.example.invalid/checkout"}
        raise AssertionError(f"unexpected tool call: {tool}")

    def fake_http_get(url: str, dest: str) -> None:
        dests.append(dest)
        shutil.copyfile(FIXTURES / "lorem-ipsum-2pages.pdf", dest)

    monkeypatch.setattr(ocr_util, "activity_heartbeat", lambda payload: None)
    monkeypatch.setattr(
        pdf_scanner_processor, "file_client", lambda connector: object()
    )
    monkeypatch.setattr(pdf_scanner_processor, "nc_call", fake_nc_call)
    monkeypatch.setattr(pdf_scanner_processor, "http_get", fake_http_get)

    entry = {
        "name": "../escape.pdf",
        "path": "/Inbox/../escape.pdf",
        "size": 1,
        "order": 1,
    }
    result = asyncio.run(pdf_scanner_processor.analyze_scan_file(entry))

    assert result["page_count"] == 2, result
    (dest,) = dests
    assert Path(dest).name == "escape.pdf"
    assert Path(dest).parent.name.startswith("scan-")
