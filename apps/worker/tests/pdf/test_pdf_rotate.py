# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the pdf-rotate workflow: the real PDF operation, input schema, and discovery."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pydantic
import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject
from worker.workflows.pdf.steps import pdf_rotate
from worker.workflows.pdf.steps.pdf_rotate import (
    PdfRotateInput,
    PdfRotateWorkflow,
)
from worker.workflows.util import pdf_ops
from worker.workflows.util.pdf_ops import (
    ROTATION_VALUES,
    rotate_pdf,
)

pytestmark = pytest.mark.integration

A4_W_PT, A4_H_PT = 595.28, 841.89


def _pdf(path: str, page_count: int = 3, rotation: int = 0) -> None:
    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=A4_W_PT, height=A4_H_PT)
    if rotation:
        for page in writer.pages:
            page.rotation = rotation
    with open(path, "wb") as handle:
        writer.write(handle)


def _pdf_with_text(path: str) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=A4_W_PT, height=A4_H_PT)
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 100 700 Td (Hello) Tj ET")
    page[NameObject("/Contents")] = content
    with open(path, "wb") as handle:
        writer.write(handle)


class TestRotatePdf:
    def test_all_pages_by_default(self, tmp_path: Path) -> None:
        src = str(tmp_path / "doc.pdf")
        out = str(tmp_path / "out.pdf")
        _pdf(src, page_count=3)
        details = rotate_pdf(src, out, [], 90)
        pages = PdfReader(out).pages
        assert [p.rotation for p in pages] == [90, 90, 90]
        assert [d["rotate_after"] for d in details] == [90, 90, 90]
        assert [d["rotate_before"] for d in details] == [0, 0, 0]
        assert [d["page"] for d in details] == [1, 2, 3]

    def test_selected_pages_only(self, tmp_path: Path) -> None:
        src = str(tmp_path / "doc.pdf")
        out = str(tmp_path / "out.pdf")
        _pdf(src, page_count=4)
        details = rotate_pdf(src, out, [2, 4], 180)
        assert [p.rotation for p in PdfReader(out).pages] == [0, 180, 0, 180]
        assert [d["rotate_after"] for d in details] == [0, 180, 0, 180]

    def test_minus_90_is_alias_for_270(self, tmp_path: Path) -> None:
        src = str(tmp_path / "doc.pdf")
        out = str(tmp_path / "out.pdf")
        _pdf(src, page_count=1)
        (detail,) = rotate_pdf(src, out, [], -90)
        assert detail["rotate_after"] == 270
        assert PdfReader(out).pages[0].rotation == 270

    def test_added_to_existing_rotation_modulo_360(self, tmp_path: Path) -> None:
        src = str(tmp_path / "doc.pdf")
        out = str(tmp_path / "out.pdf")
        _pdf(src, page_count=2, rotation=270)
        details = rotate_pdf(src, out, [], 90)
        # (270 + 90) % 360 = 0: canonical positive range kept
        assert [d["rotate_before"] for d in details] == [270, 270]
        assert [d["rotate_after"] for d in details] == [0, 0]
        assert [p.rotation for p in PdfReader(out).pages] == [0, 0]

    def test_out_of_range_page_is_hard_error(self, tmp_path: Path) -> None:
        src = str(tmp_path / "doc.pdf")
        _pdf(src, page_count=2)
        for bad in (0, 3, -1):
            with pytest.raises(ValueError, match="out of range"):
                rotate_pdf(src, str(tmp_path / "out.pdf"), [bad], 90)

    def test_content_stream_untouched(self, tmp_path: Path) -> None:
        src = str(tmp_path / "text.pdf")
        out = str(tmp_path / "out.pdf")
        _pdf_with_text(src)
        rotate_pdf(src, out, [], 90)
        contents = PdfReader(out).pages[0].get_contents()
        assert contents is not None
        data = contents.get_data()
        assert b"(Hello) Tj" in data

    def test_reversible_by_inverse_rotation(self, tmp_path: Path) -> None:
        src = str(tmp_path / "doc.pdf")
        mid = str(tmp_path / "mid.pdf")
        back = str(tmp_path / "back.pdf")
        _pdf(src, page_count=2, rotation=90)
        rotate_pdf(src, mid, [], 90)
        rotate_pdf(mid, back, [], 270)
        assert [p.rotation for p in PdfReader(back).pages] == [90, 90]

    def test_page_cap_enforced(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(pdf_ops, "MAX_PAGES", 1)
        src = str(tmp_path / "two.pdf")
        _pdf(src, page_count=2)
        with pytest.raises(ValueError, match="MAX_PAGES"):
            rotate_pdf(src, str(tmp_path / "out.pdf"), [], 90)


class TestRotateInputSchema:
    def test_defaults(self) -> None:
        model = PdfRotateInput(target_path="/D/doc.pdf")
        assert model.pages == []
        assert model.rotation == 90
        assert model.keep_original is False and model.apply_changes is True

    def test_rotation_closed_set(self) -> None:
        for value in ROTATION_VALUES:
            assert (
                PdfRotateInput(target_path="/D/doc.pdf", rotation=value).rotation
                == value
            )
        for bad in (0, 45, -45, -180, 360):
            with pytest.raises(pydantic.ValidationError, match="rotation"):
                PdfRotateInput(target_path="/D/doc.pdf", rotation=bad)

    def test_pages_list(self) -> None:
        model = PdfRotateInput(target_path="/D/doc.pdf", pages=[1, 3])
        assert model.pages == [1, 3]


class TestDiscovery:
    def test_workflow_registered(self) -> None:
        names = {
            workflows.get_workflow_definition(c).name
            for c in workflows.discover_all_workflows_in_package("worker.workflows")
        }
        assert "pdf-rotate" in names
        assert pdf_rotate.WORKFLOW_META["display_name"] == "PDF: Rotate"


def _write_calls(record_path: str, entry: dict[str, Any]) -> None:
    with open(record_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def _read_calls(record_path: str) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in Path(record_path).read_text(encoding="utf-8").splitlines()
    ]


def _unwrap_result(raw: Any) -> Any:
    return raw["result"] if isinstance(raw, dict) and "result" in raw else raw


PAGE_DETAILS = [
    {"page": 1, "rotate_before": 0, "rotate_after": 90},
    {"page": 2, "rotate_before": 0, "rotate_after": 90},
]


def _fake_rotate(record_path: str, result: dict[str, Any]) -> Any:
    @workflows.activity(name="rotate-file")
    async def fake_rotate(
        target_path: str,
        pages: list[int],
        rotation: int,
        apply_changes: bool,
        keep_original: bool = False,
        connector: str = "",
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "rotate",
                "path": target_path,
                "pages": pages,
                "rotation": rotation,
                "apply": apply_changes,
                "keep_original": keep_original,
                "connector": connector,
            },
        )
        action = result.get("action", "rotated")
        return {
            "target": target_path,
            "kind": "file",
            "applied": action == "rotated",
            "actions": [
                {
                    "path": target_path,
                    "action": action,
                    "pages": pages if pages else "all",
                    "rotation": rotation,
                    **({k: v for k, v in result.items() if k != "action"}),
                }
            ],
        }

    return fake_rotate


async def _run(
    temporal_env: Any,
    record_path: str,
    wf_input: PdfRotateInput,
    rotate_result: dict[str, Any],
) -> Any:
    async with create_test_worker(
        temporal_env,
        [PdfRotateWorkflow],
        activities=[_fake_rotate(record_path, rotate_result)],
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfRotateWorkflow.run,
            wf_input,
            id=f"test-rotate-{Path(record_path).stem}",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        return _unwrap_result(raw)


async def test_apply_run_reports_rotated(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfRotateInput(target_path="/D/Scan.pdf", pages=[1, 2], rotation=90),
        {"action": "rotated", "pages_count": 2, "page_details": PAGE_DETAILS},
    )
    assert raw["target"] == "/D/Scan.pdf"
    assert raw["kind"] == "file"
    assert raw["applied"] is True
    (entry,) = raw["actions"]
    assert entry["action"] == "rotated"
    assert entry["path"] == "/D/Scan.pdf"
    assert entry["pages"] == [1, 2]
    assert entry["rotation"] == 90
    assert entry["page_details"][0]["rotate_after"] == 90
    calls = _read_calls(record_path)
    assert [c["activity"] for c in calls] == ["rotate"]
    assert calls[0]["connector"] == "nextcloud"
    assert calls[0]["apply"] is True


async def test_dry_run_reports_planned_and_applies_nothing(
    temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfRotateInput(
            target_path="/D/Scan.pdf",
            rotation=270,
            apply_changes=False,
            keep_original=True,
        ),
        {"action": "planned", "pages_count": 2, "page_details": PAGE_DETAILS},
    )
    assert raw["applied"] is False
    (entry,) = raw["actions"]
    assert entry["action"] == "planned"
    assert entry["pages"] == "all"
    assert entry["rotation"] == 270
    calls = _read_calls(record_path)
    assert calls[0]["apply"] is False
    assert calls[0]["keep_original"] is True
    assert calls[0]["rotation"] == 270


async def test_activity_error_is_reported(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfRotateInput(target_path="/D/Scan.pdf", pages=[5]),
        {"action": "error", "error": "rotation failed: page number out of range: 5"},
    )
    assert raw["applied"] is False
    (entry,) = raw["actions"]
    assert entry["action"] == "error"
    assert "out of range" in entry["error"]


async def test_non_pdf_target_aborts_before_activity(
    temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfRotateInput(target_path="/D/notes.txt"),
        {"action": "rotated"},
    )
    assert raw["applied"] is False
    (entry,) = raw["actions"]
    assert entry["action"] == "error"
    assert "PDF" in entry["error"]
    assert not Path(record_path).exists()


async def test_unknown_connector_aborts_before_activity(
    temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfRotateInput(target_path="/D/Scan.pdf", connector="bogus"),
        {"action": "rotated"},
    )
    (entry,) = raw["actions"]
    assert entry["action"] == "error"
    assert "bogus" in raw["error"]
    assert "nextcloud" in raw["error"]
    assert not Path(record_path).exists()
