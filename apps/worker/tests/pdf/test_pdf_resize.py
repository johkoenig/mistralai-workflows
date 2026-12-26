# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the pdf-resize workflow: frame resolution, scale factors, the real PDF operation, input schema, and discovery."""

import json
import re
from collections.abc import Callable, Coroutine
from datetime import timedelta
from pathlib import Path
from typing import Any

import pydantic
import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from pypdf import PageObject, PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject
from temporalio.testing import WorkflowEnvironment
from worker.workflows.pdf.steps import pdf_resize
from worker.workflows.pdf.steps.pdf_resize import (
    PdfResizeInput,
    PdfResizeWorkflow,
)
from worker.workflows.util import pdf_ops
from worker.workflows.util.pdf_ops import (
    PT_PER_MM,
    resize_pdf,
    resize_scale_factor,
    resolve_target_frame_mm,
)

pytestmark = pytest.mark.integration

_ActivityFunc = Callable[..., Coroutine[Any, Any, dict[str, Any]]]

LETTER_W_PT, LETTER_H_PT = 612.0, 792.0
A4_W_MM, A4_H_MM = 210.0, 297.0
A4_W_PT, A4_H_PT = A4_W_MM * PT_PER_MM, A4_H_MM * PT_PER_MM


def _pdf(path: str, pages: list[tuple[float, float]], rotation: int = 0) -> None:
    writer = PdfWriter()
    for width, height in pages:
        writer.add_blank_page(width=width, height=height)
    if rotation:
        for page in writer.pages:
            page.rotation = rotation
    with open(path, "wb") as handle:
        writer.write(handle)


def _pdf_with_text(path: str, width: float, height: float) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=width, height=height)
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 100 700 Td (Hello) Tj ET")
    page[NameObject("/Contents")] = content
    with open(path, "wb") as handle:
        writer.write(handle)


def _mediabox_mm(page: PageObject) -> tuple[float, float]:
    return (
        round(float(page.mediabox.width) / PT_PER_MM, 2),
        round(float(page.mediabox.height) / PT_PER_MM, 2),
    )


class TestResolveTargetFrame:
    def test_named_sizes_portrait_by_default_orientation(self) -> None:
        assert resolve_target_frame_mm("A4", "portrait", 0, 0, 500, 700) == (
            210.0,
            297.0,
        )
        assert resolve_target_frame_mm("A3", "portrait", 0, 0, 500, 700) == (
            297.0,
            420.0,
        )
        assert resolve_target_frame_mm("A5", "portrait", 0, 0, 500, 700) == (
            148.0,
            210.0,
        )
        assert resolve_target_frame_mm("Letter", "portrait", 0, 0, 500, 700) == (
            215.9,
            279.4,
        )

    def test_landscape_swaps(self) -> None:
        assert resolve_target_frame_mm("A4", "landscape", 0, 0, 500, 700) == (
            297.0,
            210.0,
        )

    def test_auto_follows_page_orientation(self) -> None:
        assert resolve_target_frame_mm("A4", "auto", 0, 0, 297.0, 210.0) == (
            297.0,
            210.0,
        )
        assert resolve_target_frame_mm("A4", "auto", 0, 0, 210.0, 297.0) == (
            210.0,
            297.0,
        )

    def test_custom_ignores_orientation(self) -> None:
        assert resolve_target_frame_mm(
            "custom", "landscape", 100.5, 50.0, 297.0, 210.0
        ) == (100.5, 50.0)


class TestResizeScaleFactor:
    def test_none_never_scales(self) -> None:
        assert resize_scale_factor("none", 100, 100, 500, 500) == 1.0

    def test_shrink_only_on_overflow(self) -> None:
        # Letter (612x792) into A4: width overflows, factor = 595.28/612 <= 1
        factor = resize_scale_factor(
            "shrink", LETTER_W_PT, LETTER_H_PT, A4_W_PT, A4_H_PT
        )
        assert factor == pytest.approx(A4_W_PT / LETTER_W_PT)
        assert factor <= 1.0

    def test_shrink_noop_when_fitting(self) -> None:
        # A4 into A3 (larger frame): no overflow, nothing scaled
        assert (
            resize_scale_factor(
                "shrink", A4_W_PT, A4_H_PT, 297.0 * PT_PER_MM, 420.0 * PT_PER_MM
            )
            == 1.0
        )

    def test_fit_fills_one_dimension_and_may_enlarge(self) -> None:
        # A4 -> A5 is a sqrt(2) pair: exact fit, factor = 1/sqrt(2)
        factor = resize_scale_factor(
            "fit", A4_W_PT, A4_H_PT, 148.0 * PT_PER_MM, 210.0 * PT_PER_MM
        )
        assert factor == pytest.approx(210.0 / 297.0)
        # A5 -> A4 enlarges (A5's 148 mm is the rounded DIN value, so the
        # exact ratio is 210/148, slightly above sqrt(2))
        factor_up = resize_scale_factor(
            "fit", 148.0 * PT_PER_MM, 210.0 * PT_PER_MM, A4_W_PT, A4_H_PT
        )
        assert factor_up == pytest.approx(210.0 / 148.0)
        assert factor_up > 1.0


class TestResizePdf:
    def test_none_centers_and_sets_boxes(self, tmp_path: Path) -> None:
        src = str(tmp_path / "letter.pdf")
        out = str(tmp_path / "out.pdf")
        _pdf(src, [(LETTER_W_PT, LETTER_H_PT)])
        details = resize_pdf(src, out, "A4", "auto", 0, 0, "none")
        page = PdfReader(out).pages[0]
        assert _mediabox_mm(page) == (210.0, 297.0)
        assert _mediabox_mm(page) == (
            round(float(page.cropbox.width) / PT_PER_MM, 2),
            round(float(page.cropbox.height) / PT_PER_MM, 2),
        )
        (detail,) = details
        assert detail["page"] == 1
        assert detail["size_before"] == [215.9, 279.4]
        assert detail["size_after"] == [210.0, 297.0]
        # centered: symmetric margin on the wider (height) axis, none on width
        assert detail["offset"][0] == pytest.approx((210.0 - 215.9) / 2, abs=0.01)
        assert detail["offset"][1] == pytest.approx((297.0 - 279.4) / 2, abs=0.01)
        assert "scale_factor" not in detail

    def test_shrink_scales_just_enough(self, tmp_path: Path) -> None:
        src = str(tmp_path / "letter.pdf")
        out = str(tmp_path / "out.pdf")
        _pdf_with_text(src, LETTER_W_PT, LETTER_H_PT)
        (detail,) = resize_pdf(src, out, "A4", "auto", 0, 0, "shrink")
        expected = A4_W_PT / LETTER_W_PT
        assert detail["scale_factor"] == pytest.approx(round(expected, 6), abs=1e-6)
        # content stream carries one uniform ctm: factor on both axes
        contents = PdfReader(out).pages[0].get_contents()
        assert contents is not None
        data = contents.get_data().decode("latin-1")
        match = re.search(r"([\d.]+) 0\.0 0\.0 ([\d.]+) (-?[\d.]+) (-?[\d.]+) cm", data)
        assert match is not None
        assert float(match.group(1)) == pytest.approx(float(match.group(2)))

    def test_fit_sqrt2_pair_is_exact(self, tmp_path: Path) -> None:
        src = str(tmp_path / "a4.pdf")
        out = str(tmp_path / "out.pdf")
        _pdf(src, [(A4_W_PT, A4_H_PT)])
        (detail,) = resize_pdf(src, out, "A5", "auto", 0, 0, "fit")
        assert detail["scale_factor"] == pytest.approx(
            round(210.0 / 297.0, 6), abs=1e-6
        )
        assert detail["size_after"] == [148.0, 210.0]
        assert PdfReader(out).pages[0].mediabox.width == pytest.approx(
            148.0 * PT_PER_MM
        )

    def test_orientation_forced_on_landscape_page(self, tmp_path: Path) -> None:
        src = str(tmp_path / "landscape.pdf")
        out = str(tmp_path / "out.pdf")
        _pdf(src, [(LETTER_H_PT, LETTER_W_PT)])  # 792x612 = landscape
        (auto,) = resize_pdf(
            src, str(tmp_path / "auto.pdf"), "A4", "auto", 0, 0, "none"
        )
        assert auto["size_after"] == [297.0, 210.0]
        (portrait,) = resize_pdf(src, out, "A4", "portrait", 0, 0, "none")
        assert portrait["size_after"] == [210.0, 297.0]
        assert _mediabox_mm(PdfReader(out).pages[0]) == (210.0, 297.0)

    def test_custom_size(self, tmp_path: Path) -> None:
        src = str(tmp_path / "a4.pdf")
        out = str(tmp_path / "out.pdf")
        _pdf(src, [(A4_W_PT, A4_H_PT)])
        (detail,) = resize_pdf(src, out, "custom", "auto", 100.5, 50.0, "none")
        assert detail["size_after"] == [100.5, 50.0]
        assert _mediabox_mm(PdfReader(out).pages[0]) == (100.5, 50.0)

    def test_rotated_page_visible_frame_matches_target(self, tmp_path: Path) -> None:
        src = str(tmp_path / "rot.pdf")
        out = str(tmp_path / "out.pdf")
        _pdf(src, [(LETTER_W_PT, LETTER_H_PT)], rotation=90)
        (detail,) = resize_pdf(src, out, "A4", "auto", 0, 0, "none")
        page = PdfReader(out).pages[0]
        # /Rotate 90 kept: visible size is the swapped user-space box
        assert page.rotation == 90
        assert detail["size_before"] == [279.4, 215.9]
        assert detail["size_after"] == [297.0, 210.0]
        assert _mediabox_mm(page) == (210.0, 297.0)

    def test_text_layer_survives_transformation(self, tmp_path: Path) -> None:
        src = str(tmp_path / "text.pdf")
        out = str(tmp_path / "out.pdf")
        _pdf_with_text(src, LETTER_W_PT, LETTER_H_PT)
        resize_pdf(src, out, "A4", "auto", 0, 0, "fit")
        contents = PdfReader(out).pages[0].get_contents()
        assert contents is not None
        data = contents.get_data()
        assert b"(Hello) Tj" in data

    def test_reversible_by_resizing_to_original_size(self, tmp_path: Path) -> None:
        src = str(tmp_path / "letter.pdf")
        mid = str(tmp_path / "a4.pdf")
        back = str(tmp_path / "back.pdf")
        _pdf_with_text(src, LETTER_W_PT, LETTER_H_PT)
        resize_pdf(src, mid, "A4", "auto", 0, 0, "none")
        resize_pdf(mid, back, "Letter", "auto", 0, 0, "none")
        page = PdfReader(back).pages[0]
        assert _mediabox_mm(page) == (215.9, 279.4)
        # the two stacked ctm matrices compose to (approximately) the identity
        contents = page.get_contents()
        assert contents is not None
        data = contents.get_data().decode("latin-1")
        matrices = [
            [float(v) for v in m]
            for m in re.findall(
                r"([\d.e+-]+) ([\d.e+-]+) ([\d.e+-]+) ([\d.e+-]+) (-?[\d.e+-]+) (-?[\d.e+-]+) cm",
                data,
            )
        ]
        assert len(matrices) == 2
        a, b = matrices[0], matrices[1]
        composed = [
            b[0] * a[0] + b[1] * a[2],
            b[0] * a[1] + b[1] * a[3],
            b[2] * a[0] + b[3] * a[2],
            b[2] * a[1] + b[3] * a[3],
            b[4] * a[0] + b[5] * a[2] + a[4],
            b[4] * a[1] + b[5] * a[3] + a[5],
        ]
        assert composed == pytest.approx([1.0, 0.0, 0.0, 1.0, 0.0, 0.0], abs=1e-6)

    def test_page_cap_enforced(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(pdf_ops, "MAX_PAGES", 1)
        src = str(tmp_path / "two.pdf")
        _pdf(src, [(A4_W_PT, A4_H_PT), (A4_W_PT, A4_H_PT)])
        with pytest.raises(ValueError, match="MAX_PAGES"):
            resize_pdf(src, str(tmp_path / "out.pdf"), "A4", "auto", 0, 0, "none")


class TestResizeInputSchema:
    def test_defaults(self) -> None:
        model = PdfResizeInput(target_path="/D/doc.pdf")
        assert model.target_size == "A4"
        assert model.orientation == "auto"
        assert model.scale == "none"
        assert model.width_mm == 0.0 and model.height_mm == 0.0
        assert model.keep_original is False and model.apply_changes is True

    def test_target_size_case_insensitive_and_rejected(self) -> None:
        assert (
            PdfResizeInput(target_path="/D/doc.pdf", target_size="a4").target_size
            == "A4"
        )
        assert (
            PdfResizeInput(target_path="/D/doc.pdf", target_size="Letter").target_size
            == "Letter"
        )
        with pytest.raises(pydantic.ValidationError, match="target_size"):
            PdfResizeInput(target_path="/D/doc.pdf", target_size="A2")

    def test_orientation_and_scale_rejected(self) -> None:
        with pytest.raises(pydantic.ValidationError, match="orientation"):
            PdfResizeInput(target_path="/D/doc.pdf", orientation="diagonal")
        with pytest.raises(pydantic.ValidationError, match="scale"):
            PdfResizeInput(target_path="/D/doc.pdf", scale="stretch")
        assert PdfResizeInput(target_path="/D/doc.pdf", scale="FIT").scale == "fit"

    def test_custom_requires_positive_one_decimal_dims(self) -> None:
        ok = PdfResizeInput(
            target_path="/D/doc.pdf", target_size="custom", width_mm=100.5, height_mm=50
        )
        assert (ok.width_mm, ok.height_mm) == (100.5, 50.0)
        bad_dims: list[dict[str, Any]] = [
            {"width_mm": 0, "height_mm": 50},
            {"width_mm": 100, "height_mm": -1},
        ]
        for bad in bad_dims:
            with pytest.raises(pydantic.ValidationError, match="positive"):
                PdfResizeInput(target_path="/D/doc.pdf", target_size="custom", **bad)
        with pytest.raises(pydantic.ValidationError, match="one decimal"):
            PdfResizeInput(
                target_path="/D/doc.pdf",
                target_size="custom",
                width_mm=100.55,
                height_mm=50,
            )

    def test_dims_ignored_without_custom(self) -> None:
        model = PdfResizeInput(
            target_path="/D/doc.pdf", target_size="A4", width_mm=999, height_mm=999
        )
        assert model.target_size == "A4"


class TestDiscovery:
    def test_workflow_registered(self) -> None:
        names = {
            workflows.get_workflow_definition(c).name
            for c in workflows.discover_all_workflows_in_package("worker.workflows")
        }
        assert "pdf-resize" in names
        assert pdf_resize.WORKFLOW_META["display_name"] == "PDF: Resize"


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
    {
        "page": 1,
        "size_before": [215.9, 279.4],
        "size_after": [210.0, 297.0],
        "offset": [-2.95, 8.8],
        "scale_factor": 0.972418,
    }
]


def _fake_resize(record_path: str, result: dict[str, Any]) -> _ActivityFunc:
    @workflows.activity(name="resize-file")
    async def fake_resize(
        target_path: str,
        target_size: str,
        orientation: str,
        width_mm: float,
        height_mm: float,
        scale: str,
        apply_changes: bool,
        keep_original: bool = False,
        connector: str = "",
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "resize",
                "path": target_path,
                "target_size": target_size,
                "orientation": orientation,
                "width_mm": width_mm,
                "height_mm": height_mm,
                "scale": scale,
                "apply": apply_changes,
                "keep_original": keep_original,
                "connector": connector,
            },
        )
        action = result.get("action", "resized")
        return {
            "target": target_path,
            "kind": "file",
            "applied": action == "resized",
            "actions": [
                {
                    "path": target_path,
                    "action": action,
                    "target_size": target_size,
                    "orientation": orientation,
                    "scale": scale,
                    **({k: v for k, v in result.items() if k != "action"}),
                }
            ],
        }

    return fake_resize


async def _run(
    temporal_env: WorkflowEnvironment,
    record_path: str,
    wf_input: PdfResizeInput,
    resize_result: dict[str, Any],
) -> Any:
    async with create_test_worker(
        temporal_env,
        [PdfResizeWorkflow],
        activities=[_fake_resize(record_path, resize_result)],
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfResizeWorkflow.run,
            wf_input,
            id=f"test-resize-{Path(record_path).stem}",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        return _unwrap_result(raw)


async def test_apply_run_reports_resized(temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfResizeInput(target_path="/D/Scan.pdf", target_size="A4", scale="shrink"),
        {"action": "resized", "pages": 1, "page_details": PAGE_DETAILS},
    )
    assert raw["target"] == "/D/Scan.pdf"
    assert raw["kind"] == "file"
    assert raw["applied"] is True
    (entry,) = raw["actions"]
    assert entry["action"] == "resized"
    assert entry["path"] == "/D/Scan.pdf"
    assert entry["target_size"] == "A4"
    assert entry["orientation"] == "auto"
    assert entry["scale"] == "shrink"
    assert entry["pages"] == 1
    assert entry["page_details"][0]["scale_factor"] == 0.972418
    calls = _read_calls(record_path)
    assert [c["activity"] for c in calls] == ["resize"]
    assert calls[0]["connector"] == "nextcloud"
    assert calls[0]["apply"] is True


async def test_dry_run_reports_planned_and_applies_nothing(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfResizeInput(
            target_path="/D/Scan.pdf",
            target_size="custom",
            width_mm=100.5,
            height_mm=50,
            apply_changes=False,
            keep_original=True,
        ),
        {"action": "planned", "pages": 1, "page_details": PAGE_DETAILS},
    )
    assert raw["applied"] is False
    (entry,) = raw["actions"]
    assert entry["action"] == "planned"
    assert entry["page_details"][0]["size_after"] == [210.0, 297.0]
    calls = _read_calls(record_path)
    assert calls[0]["apply"] is False
    assert calls[0]["keep_original"] is True
    assert calls[0]["target_size"] == "custom"
    assert calls[0]["width_mm"] == 100.5


async def test_activity_error_is_reported(temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfResizeInput(target_path="/D/Scan.pdf"),
        {"action": "error", "error": "resizing failed: PDF is encrypted"},
    )
    assert raw["applied"] is False
    (entry,) = raw["actions"]
    assert entry["action"] == "error"
    assert "encrypted" in entry["error"]


async def test_non_pdf_target_aborts_before_activity(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfResizeInput(target_path="/D/notes.txt"),
        {"action": "resized"},
    )
    assert raw["applied"] is False
    (entry,) = raw["actions"]
    assert entry["action"] == "error"
    assert "PDF" in entry["error"]
    assert not Path(record_path).exists()


async def test_unknown_connector_aborts_before_activity(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    raw = await _run(
        temporal_env,
        record_path,
        PdfResizeInput(target_path="/D/Scan.pdf", connector="bogus"),
        {"action": "resized"},
    )
    (entry,) = raw["actions"]
    assert entry["action"] == "error"
    assert "bogus" in raw["error"]
    assert "nextcloud" in raw["error"]
    assert not Path(record_path).exists()
