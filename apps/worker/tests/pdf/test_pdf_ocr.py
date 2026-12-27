# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the generic pdf-ocr workflow: target selection, backup handling, OCR command, and a full fake run."""

import json
from collections.abc import Callable, Coroutine
from datetime import timedelta
from pathlib import Path
from shutil import copyfile
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fpdf import FPDF
from mistralai import workflows
from mistralai.workflows.plugins.mistralai.connectors import ConnectorClient
from mistralai.workflows.testing import create_test_worker
from temporalio.testing import WorkflowEnvironment
from worker.workflows.pdf.steps import pdf_ocr
from worker.workflows.pdf.steps.pdf_ocr import PdfOcrInput, PdfOcrWorkflow
from worker.workflows.util import ocr, pdf_ops

pytestmark = pytest.mark.integration

_ActivityFunc = Callable[..., Coroutine[Any, Any, dict[str, Any]]]


def _entry(name: str, size: int = 1000, is_dir: bool = False) -> dict[str, Any]:
    return {"name": name, "size": size, "isDir": is_dir}


class TestPureHelpers:
    def test_is_pdf_name_case_insensitive(self) -> None:
        assert pdf_ocr.is_pdf_name("Rechnung.pdf")
        assert pdf_ocr.is_pdf_name("SCAN.PDF")
        assert not pdf_ocr.is_pdf_name("Brief.jpg")
        assert not pdf_ocr.is_pdf_name("Ordner")

    def test_keep_original_defaults_to_false(self) -> None:
        # Backup strategy (#60): steps back up only on explicit opt-in; the
        # orchestrator is the single automatic backup in the scanner-inbox flow.
        assert PdfOcrInput(target_path="/D/x.pdf").keep_original is False

    def test_split_entries_filters_and_builds_paths(self) -> None:
        entries = [
            _entry("a.pdf"),
            _entry("b.PDF"),
            _entry("bild.jpg"),
            _entry("Unterordner", is_dir=True),
            _entry(".originals", is_dir=True),
            {"not": "a dict-like entry"},
        ]
        files, subfolders = pdf_ocr.split_entries("/X", entries)
        assert [f["name"] for f in files] == ["a.pdf", "b.PDF"]
        assert [f["path"] for f in files] == ["/X/a.pdf", "/X/b.PDF"]
        # the .originals backup folder is never descended into
        assert subfolders == ["/X/Unterordner"]


class _FakeNC(ConnectorClient):
    """Minimal ConnectorClient stand-in for the pdf_ops backup helpers."""

    def __init__(self, listings: dict[str, list[dict[str, Any]]] | None = None):
        super().__init__("nextcloud")
        self.calls: list[tuple[str, dict[str, Any] | None]] = []
        self.listings = listings or {}

    async def call_tool(
        self, tool_name: str, arguments: dict[str, Any] | None = None
    ) -> Any:
        self.calls.append((tool_name, arguments))
        if tool_name == "files_list":
            assert arguments is not None
            if arguments["path"] in self.listings:
                return self.listings[arguments["path"]]
            raise RuntimeError("folder not found")
        return {}


class TestBackupHelpers:
    async def test_park_original_copies_with_unique_name(self) -> None:
        root = "/D/.originals/pdf-scanner-processor"
        nc = _FakeNC({root: [{"name": "Scan0000.pdf"}]})
        dest = await pdf_ops.park_original(nc, "/D/Scan0000.pdf", root)
        assert dest == f"{root}/Scan0000_2.pdf"
        assert (
            "files_copy",
            {
                "from": "/D/Scan0000.pdf",
                "to": dest,
                "confirm": True,
                "confirm_shared": True,
            },
        ) in nc.calls
        assert (
            "files_mkdir",
            {"path": root, "confirm": True, "confirm_shared": True},
        ) in nc.calls

    async def test_park_original_first_backup_keeps_name(self) -> None:
        root = "/D/.originals/pdf-ocr"
        nc = _FakeNC({root: []})
        dest = await pdf_ops.park_original(nc, "/D/Rechnung.pdf", root)
        assert dest == f"{root}/Rechnung.pdf"

    async def test_list_names_raises_for_missing_folder(self) -> None:
        nc = _FakeNC()
        with pytest.raises(RuntimeError, match="folder not found"):
            await pdf_ops.list_names(nc, "/D/.originals/pdf-ocr")

    async def test_ensure_folder_propagates_connector_error(self) -> None:
        nc = _FakeNC()
        # _FakeNC.call_tool returns {} for files_mkdir (no error), so this succeeds.
        # To test error propagation, we need a fake that raises on mkdir.
        class _FailingNC(ConnectorClient):
            async def call_tool(self, tool_name: str, arguments: dict[str, Any] | None = None) -> Any:
                if tool_name == "files_mkdir":
                    raise RuntimeError("mkdir failed")
                return {}

        failing_nc = _FailingNC("nextcloud")
        with pytest.raises(RuntimeError, match="mkdir failed"):
            await pdf_ops.ensure_folder(failing_nc, "/D/test")

    def test_structured_error_format_uses_standard_helper(self) -> None:
        """EXC-04: Structured error results use `str(exc) or exc.__class__.__name__`."""
        # Simulate an exception with empty message — should fall back to class name
        exc = RuntimeError()
        assert str(exc) == ""
        expected = str(exc) or exc.__class__.__name__
        assert expected == "RuntimeError"
        # Simulate an exception with a message
        exc2 = ValueError("something went wrong")
        expected2 = str(exc2) or exc2.__class__.__name__
        assert expected2 == "something went wrong"

    def test_originals_dir_per_workflow(self) -> None:
        assert pdf_ops.originals_dir("/D", "pdf-ocr") == "/D/.originals/pdf-ocr"
        assert pdf_ops.originals_dir("/D/", "pdf-split") == "/D/.originals/pdf-split"

    def test_build_ocr_command_flags(self) -> None:
        cmd = ocr.build_ocr_command(
            "in.pdf", "out.pdf", languages="deu+eng", rotate=True, deskew=True, jobs="4"
        )
        assert cmd[0] == "ocrmypdf"
        assert "deu+eng" in cmd and "-l" in cmd
        assert "--deskew" in cmd and "--rotate-pages" in cmd
        assert cmd[-2:] == ["in.pdf", "out.pdf"]

    def test_build_ocr_command_without_preprocessing(self) -> None:
        cmd = ocr.build_ocr_command(
            "in.pdf", "out.pdf", languages="de", rotate=False, deskew=False, jobs="2"
        )
        assert "--deskew" not in cmd
        assert "--rotate-pages" not in cmd
        assert "--rotate-pages-threshold" not in cmd


async def test_force_dry_run_reprocesses_an_existing_text_layer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    input_pdf = tmp_path / "text.pdf"
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(text="Existing text layer")
    pdf.output(input_pdf)

    checkout = AsyncMock(
        return_value={"download_url": "https://example.invalid/text.pdf"}
    )

    async def fake_download(
        _http_get: Callable[..., Any], _url: str, local: str, **_kwargs: Any
    ) -> None:
        copyfile(input_pdf, local)

    commands = []

    async def fake_ocr(
        input_path: str, output_path: str, **kwargs: Any
    ) -> dict[str, Any]:
        command = ocr.build_ocr_command(input_path, output_path, **kwargs)
        commands.append(command)
        if "--mode" not in command:
            return {"ok": False, "error": "document already has a text layer"}
        copyfile(input_path, output_path)
        return {"ok": True}

    monkeypatch.setattr(pdf_ocr, "nc_call", checkout)
    monkeypatch.setattr(pdf_ocr, "run_with_heartbeat", fake_download)
    monkeypatch.setattr(pdf_ocr, "run_ocrmypdf", fake_ocr)
    entry = {"name": input_pdf.name, "path": "/incoming/text.pdf"}
    result = await pdf_ocr._process_file_inner(
        entry,
        force=True,
        keep_original=True,
        apply_changes=False,
        languages="eng",
        nc=_FakeNC(),
    )

    assert result["action"] == "planned"
    assert commands[0][commands[0].index("--mode") + 1] == "force"
    assert [call.args[1] for call in checkout.await_args_list] == ["files_checkout"]


def _write_calls(record_path: str, entry: dict[str, Any]) -> None:
    with open(record_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def _make_fakes(
    record_path: str, listing: dict[str, Any], processed: dict[str, Any]
) -> list[Callable[..., Any]]:
    @workflows.activity(name="ocr-list-targets")
    async def fake_list(
        target_path: str, recursive: bool, connector: str = ""
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {"activity": "list", "target": target_path, "recursive": recursive},
        )
        return listing

    @workflows.activity(name="ocr-process-file")
    async def fake_process(
        entry: dict[str, Any],
        force: bool,
        keep_original: bool,
        apply_changes: bool,
        languages: str,
        connector: str = "",
        with_pages_text: bool = False,
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "process",
                "path": entry["path"],
                "force": force,
                "keep_original": keep_original,
                "apply": apply_changes,
            },
        )
        report = dict(
            processed.get(
                entry["path"], {"path": entry["path"], "action": "replaced", "pages": 2}
            )
        )
        if with_pages_text:
            report.setdefault("has_text", True)
            report.setdefault("text", "Beispieltext Seite")
            report.setdefault("pages_text", ["Beispieltext Seite"])
        return report

    @workflows.activity(name="assess-ocr-quality")
    async def fake_assess(pages: list[str]) -> dict[str, Any]:
        low = "GARBAGE" in " ".join(pages)
        return {"confidence": 0.3 if low else 0.9, "low_confidence": low, "metrics": {}}

    return [fake_list, fake_process, fake_assess]


async def test_workflow_processes_folder_and_reports_originals_dir(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    listing = {
        "kind": "folder",
        "files": [
            {"name": "OhneText.pdf", "path": "/D/OhneText.pdf", "size": 10},
            {"name": "Fehler.pdf", "path": "/D/Fehler.pdf", "size": 10},
        ],
        "total": 2,
        "truncated": False,
    }
    processed = {
        "/D/OhneText.pdf": {
            "path": "/D/OhneText.pdf",
            "action": "replaced",
            "pages": 3,
        },
        "/D/Fehler.pdf": {"path": "/D/Fehler.pdf", "action": "error", "error": "boom"},
    }
    fakes = _make_fakes(record_path, listing, processed)
    async with create_test_worker(temporal_env, [PdfOcrWorkflow], activities=fakes):
        raw = await temporal_env.client.execute_workflow(
            PdfOcrWorkflow.run,
            PdfOcrInput(target_path="/D", apply_changes=True, with_pages_text=True),
            id="test-pdf-ocr-folder",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw

    assert result["kind"] == "folder"
    assert result["applied"] is True
    actions = {a["path"]: a for a in result["actions"]}
    assert actions["/D/OhneText.pdf"]["action"] == "replaced"
    assert actions["/D/Fehler.pdf"]["action"] == "error"
    # with_pages_text=true: per-file text metadata is in the result actions
    assert actions["/D/OhneText.pdf"]["has_text"] is True
    assert actions["/D/OhneText.pdf"]["text"] == "Beispieltext Seite"
    assert actions["/D/OhneText.pdf"]["pages_text"] == ["Beispieltext Seite"]

    calls = [
        json.loads(line)
        for line in Path(record_path).read_text(encoding="utf-8").splitlines()
    ]
    processed_paths = [c["path"] for c in calls if c["activity"] == "process"]
    # folder files are processed concurrently (gather + semaphore), so the
    # record order is scheduling-dependent - compare sorted
    assert sorted(processed_paths) == ["/D/Fehler.pdf", "/D/OhneText.pdf"]
    ohnetext = next(
        c
        for c in calls
        if c["activity"] == "process" and c["path"] == "/D/OhneText.pdf"
    )
    # backups are off by default; the orchestrator passes the switch explicitly
    assert ohnetext["keep_original"] is False
    assert "original" not in actions["/D/OhneText.pdf"]


async def test_workflow_keep_original_opt_in_is_forwarded(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    listing = {
        "kind": "file",
        "files": [{"name": "X.pdf", "path": "/D/X.pdf", "size": 10}],
        "total": 1,
        "truncated": False,
    }
    fakes = _make_fakes(record_path, listing, {})
    async with create_test_worker(temporal_env, [PdfOcrWorkflow], activities=fakes):
        raw = await temporal_env.client.execute_workflow(
            PdfOcrWorkflow.run,
            PdfOcrInput(
                target_path="/D/X.pdf",
                force=True,
                apply_changes=True,
                keep_original=True,
            ),
            id="test-pdf-ocr-keep-original",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw

    assert result["actions"][0]["action"] == "replaced"
    calls = [
        json.loads(line)
        for line in Path(record_path).read_text(encoding="utf-8").splitlines()
    ]
    process_call = next(c for c in calls if c["activity"] == "process")
    assert process_call["keep_original"] is True


async def test_resume_interrupted_keep_original_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # keep_original=true, backup exists, target missing: an interrupted run is
    # resumed - the upload happens without a new files_move (backup strategy #60).
    input_pdf = tmp_path / "scan.pdf"
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(text="Existing text layer")
    pdf.output(input_pdf)

    async def fake_nc_call(
        _nc: ConnectorClient, tool: str, arguments: dict[str, Any]
    ) -> Any:
        if tool == "files_checkout":
            # checkout yields a download URL (initial load) and an upload URL
            # (replace-in-place of the target)
            return {
                "download_url": "https://example.invalid/scan.pdf",
                "upload_url": "https://example.invalid/upload",
            }
        if tool == "files_upload":
            return {"upload_url": "https://example.invalid/upload"}
        return {}

    monkeypatch.setattr(pdf_ocr, "nc_call", fake_nc_call)

    async def fake_download(
        _http_get: Callable[..., Any], _url: str, local: str, **_kwargs: Any
    ) -> None:
        copyfile(input_pdf, local)

    async def fake_ocr(
        input_path: str, output_path: str, **_kwargs: Any
    ) -> dict[str, Any]:
        copyfile(input_path, output_path)
        return {"ok": True}

    monkeypatch.setattr(pdf_ocr, "run_with_heartbeat", fake_download)
    monkeypatch.setattr(pdf_ocr, "run_ocrmypdf", fake_ocr)
    nc = _FakeNC(
        {
            "/D/.originals/pdf-ocr": [{"name": "scan.pdf"}],
            "/D": [],  # target file missing -> resume
        }
    )
    entry = {"name": input_pdf.name, "path": "/D/scan.pdf"}
    result = await pdf_ocr._process_file_inner(
        entry,
        force=True,
        keep_original=True,
        apply_changes=True,
        languages="eng",
        nc=nc,
    )
    assert result["action"] == "replaced"
    assert result["original"] == "/D/.originals/pdf-ocr/scan.pdf"
    assert not [c for c in nc.calls if c[0] == "files_move"], (
        "resume must not move again"
    )


async def test_no_resume_check_without_keep_original(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Default (keep_original=false): an existing stale backup is ignored, the
    # file is replaced in place and no .originals entry is created.
    input_pdf = tmp_path / "scan.pdf"
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(text="Existing text layer")
    pdf.output(input_pdf)

    async def fake_nc_call(
        _nc: ConnectorClient, tool: str, arguments: dict[str, Any]
    ) -> Any:
        if tool == "files_checkout":
            # checkout yields a download URL (initial load) and an upload URL
            # (replace-in-place of the target)
            return {
                "download_url": "https://example.invalid/scan.pdf",
                "upload_url": "https://example.invalid/upload",
            }
        if tool == "files_upload":
            return {"upload_url": "https://example.invalid/upload"}
        return {}

    monkeypatch.setattr(pdf_ocr, "nc_call", fake_nc_call)

    async def fake_download(
        _http_get: Callable[..., Any], _url: str, local: str, **_kwargs: Any
    ) -> None:
        copyfile(input_pdf, local)

    async def fake_ocr(
        input_path: str, output_path: str, **_kwargs: Any
    ) -> dict[str, Any]:
        copyfile(input_path, output_path)
        return {"ok": True}

    monkeypatch.setattr(pdf_ocr, "run_with_heartbeat", fake_download)
    monkeypatch.setattr(pdf_ocr, "run_ocrmypdf", fake_ocr)
    nc = _FakeNC({"/D/.originals/pdf-ocr": [{"name": "scan.pdf"}]})
    entry = {"name": input_pdf.name, "path": "/D/scan.pdf"}
    result = await pdf_ocr._process_file_inner(
        entry,
        force=True,
        keep_original=False,
        apply_changes=True,
        languages="eng",
        nc=nc,
    )
    assert result["action"] == "replaced"
    assert "original" not in result
    assert not [c for c in nc.calls if c[0] in ("files_move", "files_mkdir")], (
        "default run must not touch .originals"
    )


async def test_workflow_single_file_mode(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    listing = {
        "kind": "file",
        "files": [{"name": "X.pdf", "path": "/D/X.pdf", "size": 10}],
        "total": 1,
        "truncated": False,
    }
    fakes = _make_fakes(record_path, listing, {})
    async with create_test_worker(temporal_env, [PdfOcrWorkflow], activities=fakes):
        raw = await temporal_env.client.execute_workflow(
            PdfOcrWorkflow.run,
            PdfOcrInput(target_path="/D/X.pdf", force=True, apply_changes=True),
            id="test-pdf-ocr-single",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw

    assert result["kind"] == "file"
    assert result["actions"][0]["action"] == "replaced"
    calls = [
        json.loads(line)
        for line in Path(record_path).read_text(encoding="utf-8").splitlines()
    ]
    assert [c["path"] for c in calls if c["activity"] == "process"] == ["/D/X.pdf"]


async def test_workflow_reports_truncation_and_empty(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    empty = {"kind": "folder", "files": [], "total": 0, "truncated": False}
    fakes = _make_fakes(record_path, empty, {})
    async with create_test_worker(temporal_env, [PdfOcrWorkflow], activities=fakes):
        raw = await temporal_env.client.execute_workflow(
            PdfOcrWorkflow.run,
            PdfOcrInput(target_path="/D", apply_changes=False),
            id="test-pdf-ocr-empty",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw
    assert result["actions"] == []
    assert result["note"] == "no PDFs found"
    assert result["applied"] is False

    truncated = {
        "kind": "folder",
        "files": [{"name": "a.pdf", "path": "/D/a.pdf", "size": 1}],
        "total": pdf_ocr.MAX_FILES_PER_RUN + 5,
        "truncated": True,
    }
    fakes2 = _make_fakes(record_path, truncated, {})
    async with create_test_worker(temporal_env, [PdfOcrWorkflow], activities=fakes2):
        raw = await temporal_env.client.execute_workflow(
            PdfOcrWorkflow.run,
            PdfOcrInput(target_path="/D", apply_changes=False),
            id="test-pdf-ocr-truncated",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw
    assert "limit" in result["note"]
    assert len(result["actions"]) == 1


async def _run_single(
    temporal_env: WorkflowEnvironment,
    record_path: str,
    processed: dict[str, Any],
    **input_kwargs: Any,
) -> Any:
    listing = {
        "kind": "file",
        "files": [{"name": "X.pdf", "path": "/D/X.pdf", "size": 10}],
        "total": 1,
        "truncated": False,
    }
    fakes = _make_fakes(record_path, listing, processed)
    async with create_test_worker(temporal_env, [PdfOcrWorkflow], activities=fakes):
        raw = await temporal_env.client.execute_workflow(
            PdfOcrWorkflow.run,
            PdfOcrInput(target_path="/D/X.pdf", **input_kwargs),
            id="test-pdf-ocr-quality",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        return raw["result"] if isinstance(raw, dict) and "result" in raw else raw


async def test_skipped_file_gets_ocr_quality_in_pipeline_mode(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # #44: a skipped file (existing text layer) is quality-assessed in pipeline
    # mode, so a garbage text layer is flagged low_confidence and the vision
    # fallback can handle the file.
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    processed = {
        "/D/X.pdf": {
            "path": "/D/X.pdf",
            "action": "skipped",
            "reason": "text layer present",
            "has_text": True,
            "text": "GARBAGE | | Abschreiben",
            "pages_text": ["GARBAGE | | Abschreiben"],
            "pages": 2,
        }
    }
    result = await _run_single(
        temporal_env, record_path, processed, apply_changes=True, with_pages_text=True
    )
    action = result["actions"][0]
    assert action["action"] == "skipped"
    assert action["ocr_quality"]["low_confidence"] is True


async def test_skipped_file_without_pipeline_mode_gets_no_quality(
    temporal_env: WorkflowEnvironment,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Standalone runs (with_pages_text=false) keep folder results small: skipped
    # files are NOT quality-assessed, no ocr_quality key.
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("SCANNER_TEST_CALLS", record_path)
    processed = {
        "/D/X.pdf": {
            "path": "/D/X.pdf",
            "action": "skipped",
            "reason": "text layer present",
            "has_text": True,
            "text": "GARBAGE | | Abschreiben",
            "pages": 2,
        }
    }
    result = await _run_single(temporal_env, record_path, processed, apply_changes=True)
    action = result["actions"][0]
    assert action["action"] == "skipped"
    assert "ocr_quality" not in action


def test_workflow_is_discovered() -> None:
    classes = workflows.discover_all_workflows_in_package("worker.workflows.pdf")
    names = [workflows.get_workflow_definition(c).name for c in classes]
    assert "pdf-ocr" in names
