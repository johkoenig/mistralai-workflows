# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the pdf-compress workflow: full runs with faked activities."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from worker.workflows.pdf.steps.pdf_compress import (
    PdfCompressInput,
    PdfCompressWorkflow,
)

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


def _make_fakes(
    record_path: str,
    listing: dict[str, Any],
    processed: dict[str, dict[str, Any]],
) -> list[Any]:
    @workflows.activity(name="ocr-list-targets")
    async def fake_list(
        target_path: str, recursive: bool, connector: str = ""
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {"activity": "list", "target": target_path, "recursive": recursive},
        )
        return listing

    @workflows.activity(name="compress-process-file")
    async def fake_process(
        entry: dict[str, Any],
        quality: str,
        pdfa: bool,
        min_savings: float,
        keep_original: bool,
        apply_changes: bool,
        connector: str = "",
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "process",
                "path": entry["path"],
                "quality": quality,
                "pdfa": pdfa,
                "min_savings": min_savings,
                "keep_original": keep_original,
                "apply": apply_changes,
            },
        )
        return dict(
            processed.get(
                entry["path"],
                {
                    "path": entry["path"],
                    "action": "replaced",
                    "pages": 3,
                    "has_text": True,
                    "size_before": 1000,
                    "size_after": 400,
                    "saved_pct": 60.0,
                    "quality": quality,
                    "pdfa": pdfa,
                },
            )
        )

    return [fake_list, fake_process]


LISTING: dict[str, Any] = {
    "kind": "folder",
    "files": [
        {"name": "Scan.pdf", "path": "/D/Scan.pdf", "size": 1000},
        {"name": "Scan0001.pdf", "path": "/D/Scan0001.pdf", "size": 1000},
    ],
    "total": 2,
    "truncated": False,
}


async def _run(
    temporal_env: Any,
    record_path: str,
    wf_input: PdfCompressInput,
    processed: dict[str, dict[str, Any]] | None = None,
) -> Any:
    fakes = _make_fakes(record_path, LISTING, processed or {})
    async with create_test_worker(
        temporal_env, [PdfCompressWorkflow], activities=fakes
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfCompressWorkflow.run,
            wf_input,
            id=f"test-compress-{Path(record_path).stem}",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        return raw["result"] if isinstance(raw, dict) and "result" in raw else raw


async def test_default_replaces_in_place_without_backup(
    temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Backup strategy (#60): default run replaces in place, keep_original=false
    # is forwarded to the activity, no .originals entry in the result.
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("COMPRESS_TEST_CALLS", record_path)
    result = await _run(
        temporal_env,
        record_path,
        PdfCompressInput(target_path="/D", apply_changes=True),
    )
    assert result["kind"] == "folder"
    assert result["applied"] is True
    actions = {a["path"]: a for a in result["actions"]}
    assert actions["/D/Scan.pdf"]["action"] == "replaced"
    assert actions["/D/Scan.pdf"]["size_before"] == 1000
    assert actions["/D/Scan.pdf"]["size_after"] == 400
    assert "original" not in actions["/D/Scan.pdf"]
    calls = _read_calls(record_path)
    process_calls = [c for c in calls if c["activity"] == "process"]
    assert len(process_calls) == 2
    assert all(c["keep_original"] is False for c in process_calls)
    assert all(c["quality"] == "archive" for c in process_calls)
    assert all(c["pdfa"] is False for c in process_calls)
    assert all(c["min_savings"] == 0.2 for c in process_calls)


async def test_keep_original_opt_in_is_forwarded(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("COMPRESS_TEST_CALLS", record_path)
    processed = {
        "/D/Scan.pdf": {
            "path": "/D/Scan.pdf",
            "action": "replaced",
            "original": "/D/.originals/pdf-compress/Scan.pdf",
            "size_before": 1000,
            "size_after": 400,
            "saved_pct": 60.0,
        }
    }
    result = await _run(
        temporal_env,
        record_path,
        PdfCompressInput(
            target_path="/D", apply_changes=True, keep_original=True, quality="web"
        ),
        processed=processed,
    )
    action = next(a for a in result["actions"] if a["path"] == "/D/Scan.pdf")
    assert action["original"] == "/D/.originals/pdf-compress/Scan.pdf"
    calls = _read_calls(record_path)
    call = next(
        c for c in calls if c["activity"] == "process" and c["path"] == "/D/Scan.pdf"
    )
    assert call["keep_original"] is True
    assert call["quality"] == "web"


async def test_dry_run_plans_with_sizes(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("COMPRESS_TEST_CALLS", record_path)
    processed = {
        "/D/Scan.pdf": {
            "path": "/D/Scan.pdf",
            "action": "planned",
            "keep_original": False,
            "size_before": 1000,
            "size_after": 500,
            "saved_pct": 50.0,
        }
    }
    result = await _run(
        temporal_env,
        record_path,
        PdfCompressInput(target_path="/D", apply_changes=False),
        processed=processed,
    )
    assert result["applied"] is False
    action = next(a for a in result["actions"] if a["path"] == "/D/Scan.pdf")
    assert action["action"] == "planned"
    assert action["size_after"] == 500


async def test_savings_below_threshold_is_skipped(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("COMPRESS_TEST_CALLS", record_path)
    processed = {
        "/D/Scan.pdf": {
            "path": "/D/Scan.pdf",
            "action": "skipped",
            "reason": "savings 5.0% below min_savings 0.2",
            "size_before": 1000,
            "size_after": 950,
            "saved_pct": 5.0,
        }
    }
    result = await _run(
        temporal_env,
        record_path,
        PdfCompressInput(target_path="/D", apply_changes=True, min_savings=0.2),
        processed=processed,
    )
    action = next(a for a in result["actions"] if a["path"] == "/D/Scan.pdf")
    assert action["action"] == "skipped"
    assert "min_savings" in action["reason"]


async def test_pdfa_failure_is_error_and_writes_nothing(
    temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # a failed PDF/A conversion leaves the original untouched: action error,
    # no upload (the fake records only process calls; the real activity would
    # not upload on error - covered by test_compress.py with real gs)
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("COMPRESS_TEST_CALLS", record_path)
    processed = {
        "/D/Scan.pdf": {
            "path": "/D/Scan.pdf",
            "action": "error",
            "error": "gs exit code 1",
            "size_before": 1000,
        }
    }
    result = await _run(
        temporal_env,
        record_path,
        PdfCompressInput(target_path="/D", apply_changes=True, pdfa=True),
        processed=processed,
    )
    action = next(a for a in result["actions"] if a["path"] == "/D/Scan.pdf")
    assert action["action"] == "error"
    assert "gs" in action["error"]
    calls = _read_calls(record_path)
    assert all(c["pdfa"] is True for c in calls if c["activity"] == "process")


async def test_unknown_profile_is_an_error_without_activities(
    temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("COMPRESS_TEST_CALLS", record_path)
    result = await _run(
        temporal_env,
        record_path,
        PdfCompressInput(target_path="/D", quality="nope", apply_changes=True),
    )
    assert result["kind"] == "error"
    assert "unknown quality" in result["error"]
    assert _read_calls(record_path) == []


def test_workflow_is_discovered() -> None:
    classes = workflows.discover_all_workflows_in_package("worker.workflows.pdf")
    names = [workflows.get_workflow_definition(c).name for c in classes]
    assert "pdf-compress" in names


def test_input_schema_documents_defaults() -> None:
    schema = PdfCompressInput.model_json_schema()["properties"]
    assert schema["keep_original"]["default"] is False
    assert schema["pdfa"]["default"] is False
    assert schema["min_savings"]["default"] == 0.2
    assert schema["quality"]["default"] == "archive"
    assert "300 dpi" in (schema["quality"].get("description") or "")
    assert "versioning" in (schema["keep_original"].get("description") or "")
