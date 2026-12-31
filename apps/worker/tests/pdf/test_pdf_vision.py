# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the pdf-vision step workflow (#218 rework).

The per-file I/O activities (vision-load-file, vision-ocr-pass,
vision-store-result) and the target listing are faked by activity name; the
workflow itself runs in the test worker. The real-fixture test at the bottom
runs the actual vision_load_file against the CC0 lorem-ipsum PDF (faked
connector/HTTP only) to prove that a PDF with an existing text layer is
processed on all pages and that invalid ranges error out.
"""

import asyncio
import json
import shutil
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from worker.workflows.pdf.steps import pdf_vision
from worker.workflows.pdf.steps.pdf_vision import (
    PdfVisionInput,
    PdfVisionWorkflow,
    vision_cleanup_workdir,
    vision_load_file,
)

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).parent / "fixtures"


def _write_calls(record_path: str, entry: dict[str, Any]) -> None:
    with open(record_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def _read_calls(record_path: str) -> list[dict[str, Any]]:
    path = Path(record_path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _make_fakes(
    record_path: str,
    vision_mode: str = "ok",
    load_mode: str = "ok",
    with_cleanup: bool = False,
) -> list[Any]:
    @workflows.activity(name="ocr-list-targets")
    async def fake_list(
        target_path: str, recursive: bool, connector: str = ""
    ) -> dict[str, Any]:
        _write_calls(record_path, {"activity": "list", "target": target_path})
        return {
            "kind": "folder",
            "files": [
                {"name": "Scan0001.pdf", "path": "/D/Scan0001.pdf", "size": 1000}
            ],
            "total": 1,
            "truncated": False,
        }

    @workflows.activity(name="vision-load-file")
    async def fake_load(
        entry: dict[str, Any],
        start_page: int | None,
        end_page: int | None,
        connector: str = "",
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "load",
                "path": entry["path"],
                "start_page": start_page,
                "end_page": end_page,
            },
        )
        if load_mode == "error":
            return {
                "path": entry["path"],
                "action": "error",
                "error": "invalid page range start_page=5 end_page=9 for a 2-page document",
                "ocr_quality": {"confidence": 0.3, "low_confidence": True},
            }
        return {
            "path": entry["path"],
            "name": entry["name"],
            "action": "vision_pass",
            "local_path": "/tmp/fake-scan.pdf",
            "workdir": "/tmp/fake-workdir",
            "page_count": 2,
            "has_text": False,
            "render_pages": [1, 2],
            "page_range": {"start": 1, "end": 2},
            "ocr_quality": {"confidence": 0.3, "low_confidence": True},
        }

    @workflows.activity(name="vision-ocr-pass", retry_policy_max_attempts=1)
    async def fake_vision(
        pdf_path: str, pages: list[int], model: str = ""
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "vision",
                "pdf_path": pdf_path,
                "pages": pages,
                "model": model,
            },
        )
        if vision_mode == "raise":
            raise RuntimeError("vision backend exploded")
        if vision_mode == "error":
            return {
                "pages_text": {},
                "text": "",
                "model": model or "mistral-small-latest",
                "confidence": 0.0,
                "low_confidence": True,
                "pages": pages,
                "error": "no pages",
            }
        return {
            "pages_text": {
                "1": "Vision Text Seite Eins",
                "2": "Vision Text Seite Zwei",
            },
            "text": "Vision Text Seite Eins\n\nVision Text Seite Zwei",
            "model": model or "mistral-small-latest",
            "confidence": 0.9,
            "low_confidence": False,
            "pages": pages,
        }

    @workflows.activity(name="vision-store-result")
    async def fake_store(
        entry: dict[str, Any],
        workdir: str,
        local_path: str,
        vision: dict[str, Any],
        apply_changes: bool,
        connector: str = "",
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "store",
                "path": entry["path"],
                "apply_changes": apply_changes,
                "text_len": len(vision.get("text", "")),
            },
        )
        return {
            "path": entry["path"],
            "action": "vision_pass" if apply_changes else "planned",
            "pages": vision.get("pages", []),
            "page_range": entry.get("page_range"),
            "model": vision.get("model"),
            "confidence": vision.get("confidence"),
            "low_confidence": vision.get("low_confidence"),
            "text": vision.get("text", ""),
            "sidecar": "/D/Scan0001.md",
        }

    fakes = [fake_list, fake_load, fake_vision, fake_store]
    if with_cleanup:

        @workflows.activity(name="vision-cleanup-workdir")
        async def fake_cleanup(workdir: str) -> dict[str, Any]:
            _write_calls(record_path, {"activity": "cleanup", "workdir": workdir})
            return {"workdir": workdir, "action": "cleaned"}

        fakes.append(fake_cleanup)
    return fakes


async def _run_vision(
    temporal_env: Any,
    tmp_path: Path,
    vision_mode: str = "ok",
    load_mode: str = "ok",
    with_cleanup: bool = False,
    **input_kwargs: Any,
) -> tuple[Any, list[dict[str, Any]]]:
    record_path = str(tmp_path / "calls.jsonl")
    fakes = _make_fakes(
        record_path,
        vision_mode=vision_mode,
        load_mode=load_mode,
        with_cleanup=with_cleanup,
    )
    async with create_test_worker(temporal_env, [PdfVisionWorkflow], activities=fakes):
        raw = await temporal_env.client.execute_workflow(
            PdfVisionWorkflow.run,
            PdfVisionInput(target_path="/D", **input_kwargs),
            id=f"test-vision-{uuid.uuid4().hex[:8]}",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw
    return result, _read_calls(record_path)


async def test_vision_pass_runs_and_stores_markdown_sidecar(temporal_env: Any, tmp_path: Path) -> None:
    result, calls = await _run_vision(temporal_env, tmp_path, apply_changes=True)
    assert result["applied"] is True
    action = result["actions"][0]
    assert action["action"] == "vision_pass"
    assert action["sidecar"] == "/D/Scan0001.md"
    assert action["text"].startswith("Vision Text Seite Eins")
    activities = [c["activity"] for c in calls]
    assert activities == ["list", "load", "vision", "store"]
    assert calls[2]["pages"] == [1, 2]
    assert calls[3]["apply_changes"] is True


async def test_dry_run_plans_without_writes(temporal_env: Any, tmp_path: Path) -> None:
    result, calls = await _run_vision(temporal_env, tmp_path, apply_changes=False)
    assert result["applied"] is False
    assert result["actions"][0]["action"] == "planned"
    # the store activity still runs (it reports the plan) but with apply off
    assert calls[-1]["activity"] == "store"
    assert calls[-1]["apply_changes"] is False


async def test_page_range_is_passed_to_the_load_activity(temporal_env: Any, tmp_path: Path) -> None:
    result, calls = await _run_vision(temporal_env, tmp_path, start_page=2, end_page=3)
    load_call = next(c for c in calls if c["activity"] == "load")
    assert load_call["start_page"] == 2
    assert load_call["end_page"] == 3
    assert result["actions"][0]["page_range"] == {"start": 1, "end": 2}


async def test_vision_activity_failure_cleans_up_via_activity(temporal_env: Any, tmp_path: Path) -> None:
    """#365: a failing vision activity must not run filesystem cleanup in
    workflow code (RestrictedWorkflowAccessError, sandbox violation); the
    workdir cleanup runs in the vision-cleanup-workdir activity and the
    workflow reaches a terminal state with a per-file error action."""
    result, calls = await _run_vision(temporal_env, tmp_path, vision_mode="raise", with_cleanup=True)
    action = result["actions"][0]
    assert action["action"] == "error"
    # the activity failure flows on as a structured error result
    assert isinstance(action["error"], str) and action["error"]
    cleanup_calls = [c for c in calls if c["activity"] == "cleanup"]
    assert len(cleanup_calls) == 1
    assert cleanup_calls[0]["workdir"] == "/tmp/fake-workdir"


async def test_vision_error_result_cleans_up_workdir(temporal_env: Any, tmp_path: Path) -> None:
    """#365: a vision result carrying an error key also releases the workdir
    via the cleanup activity instead of leaking it."""
    result, calls = await _run_vision(temporal_env, tmp_path, vision_mode="error", with_cleanup=True)
    action = result["actions"][0]
    assert action["action"] == "error"
    assert action["error"] == "no pages"
    cleanup_calls = [c for c in calls if c["activity"] == "cleanup"]
    assert len(cleanup_calls) == 1
    assert cleanup_calls[0]["workdir"] == "/tmp/fake-workdir"


async def test_invalid_page_range_ends_in_terminal_error(temporal_env: Any, tmp_path: Path) -> None:
    """#365 AC-03: invalid input ends in a terminal state with a per-file error
    action, without a heartbeat-timeout retry loop."""
    result, calls = await _run_vision(temporal_env, tmp_path, load_mode="error")
    action = result["actions"][0]
    assert action["action"] == "error"
    assert "invalid page range" in action["error"]
    assert [c["activity"] for c in calls] == ["list", "load"]


class _LoadFakeIo:
    """Faked connector/HTTP for the real vision_load_file against a fixture."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, fixture: Path):
        async def fake_nc_call(nc: Any, tool: str, arguments: dict[str, Any]) -> Any:
            if tool == "files_checkout":
                return {"download_url": "https://files.example.invalid/checkout"}
            raise AssertionError(f"unexpected tool call: {tool}")

        def fake_http_get(url: str, dest: str) -> None:
            shutil.copyfile(fixture, dest)

        from worker.workflows.util import ocr as ocr_util

        monkeypatch.setattr(ocr_util, "activity_heartbeat", lambda payload: None)
        monkeypatch.setattr(pdf_vision, "nc_call", fake_nc_call)
        monkeypatch.setattr(pdf_vision, "http_get", fake_http_get)


def _entry(name: str) -> dict[str, Any]:
    return {"name": name, "path": f"/D/{name}", "size": 1000}


def test_load_reads_all_pages_of_a_text_layer_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    # lorem-ipsum-2pages.pdf carries a (usable) text layer on both pages: the
    # vision pass must still process every page (#218, no more skip logic)
    _LoadFakeIo(monkeypatch, FIXTURES / "lorem-ipsum-2pages.pdf")
    loaded = asyncio.run(vision_load_file(_entry("lorem-ipsum-2pages.pdf"), None, None))
    assert loaded["action"] == "vision_pass"
    assert loaded["page_count"] == 2
    assert loaded["has_text"] is True
    assert loaded["render_pages"] == [1, 2]
    assert loaded["page_range"] == {"start": 1, "end": 2}
    shutil.rmtree(loaded["workdir"], ignore_errors=True)


def test_load_applies_the_inclusive_page_range(monkeypatch: pytest.MonkeyPatch) -> None:
    _LoadFakeIo(monkeypatch, FIXTURES / "lorem-ipsum-2pages.pdf")
    loaded = asyncio.run(vision_load_file(_entry("lorem-ipsum-2pages.pdf"), 2, 2))
    assert loaded["action"] == "vision_pass"
    assert loaded["render_pages"] == [2]
    assert loaded["page_range"] == {"start": 2, "end": 2}
    shutil.rmtree(loaded["workdir"], ignore_errors=True)


def test_load_rejects_a_range_beyond_the_page_count(monkeypatch: pytest.MonkeyPatch) -> None:
    _LoadFakeIo(monkeypatch, FIXTURES / "lorem-ipsum-2pages.pdf")
    loaded = asyncio.run(vision_load_file(_entry("lorem-ipsum-2pages.pdf"), 1, 5))
    assert loaded["action"] == "error"
    assert "invalid page range" in loaded["error"]


def test_cleanup_activity_removes_workdir(tmp_path: Path) -> None:
    """#365: the cleanup activity deletes the workdir of a loaded file."""
    workdir = tmp_path / "pdfvision-test"
    workdir.mkdir()
    (workdir / "scan.pdf").write_bytes(b"%PDF-1.4")
    result = asyncio.run(vision_cleanup_workdir(str(workdir)))
    assert result["action"] == "cleaned"
    assert result["workdir"] == str(workdir)
    assert not workdir.exists()


def test_cleanup_activity_tolerates_missing_or_empty_workdir(tmp_path: Path) -> None:
    """#365: cleanup is idempotent - a missing or empty workdir is a no-op."""
    missing = tmp_path / "pdfvision-missing"
    result = asyncio.run(vision_cleanup_workdir(str(missing)))
    assert result["action"] == "cleaned"
    result = asyncio.run(vision_cleanup_workdir(""))
    assert result == {"workdir": "", "action": "cleaned"}


def test_workflow_is_discovered() -> None:
    classes = workflows.discover_all_workflows_in_package("worker.workflows.pdf")
    names = {workflows.get_workflow_definition(c).name for c in classes}
    assert "pdf-vision" in names


def test_all_workflows_run_on_behalf_of_the_triggering_user() -> None:
    # on_behalf_of=True is what lets connector calls resolve the triggering
    # user's credentials (hardened deployment); without it the internal
    # connector_resolve activity gets 404 "Connector <name> not found".
    classes = workflows.discover_all_workflows_in_package("worker.workflows.pdf")
    for cls in classes:
        definition = workflows.get_workflow_definition(cls)
        assert definition.on_behalf_of is True, definition.name


def test_load_confines_traversal_names_to_workdir(monkeypatch: pytest.MonkeyPatch) -> None:
    """A connector-listed name with path segments must not escape the workdir (#236)."""
    _LoadFakeIo(monkeypatch, FIXTURES / "lorem-ipsum-2pages.pdf")
    dests: list[str] = []
    fake_get: Callable[[str, str], None] = getattr(pdf_vision, "http_get")

    def recording_get(url: str, dest: str) -> None:
        dests.append(dest)
        fake_get(url, dest)

    monkeypatch.setattr(pdf_vision, "http_get", recording_get)

    loaded = asyncio.run(vision_load_file(_entry("../escape.pdf"), None, None))
    assert loaded["action"] == "vision_pass", loaded
    (dest,) = dests
    assert Path(dest).name == "escape.pdf"
    assert Path(dest).parent.name.startswith("pdfvision-")
    shutil.rmtree(loaded["workdir"], ignore_errors=True)
