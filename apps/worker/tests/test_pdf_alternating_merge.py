"""Tests for the pdf-alternating-merge workflow: pairs input and full runs with faked activities."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from worker.workflows.steps.pdf_alternating_merge import (
    PdfAlternatingMergeInput,
    PdfAlternatingMergeWorkflow,
    entry_error,
)


def test_entry_error_validates_paths():
    assert entry_error({"front": "/x/a.pdf", "back": "/x/b.pdf"}) is None
    assert entry_error({"front": "/x/a.pdf"}) is not None
    assert entry_error({"back": "/x/b.pdf"}) is not None
    assert entry_error(["nope"]) is not None
    assert entry_error({"front": "/x/a.txt", "back": "/x/b.pdf"}) is not None
    assert entry_error({}) is not None


def _write_calls(record_path, entry):
    with open(record_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def _make_fakes(record_path, naming, folder_names):
    @workflows.activity(name="merge-list-folder-names")
    async def fake_list(folder_path: str, connector: str = "") -> list[str]:
        return list(folder_names)

    @workflows.activity(name="merge-read-pair-texts")
    async def fake_read(
        front_path: str, back_path: str, connector: str = ""
    ) -> dict[str, Any]:
        return {
            "combined_text": "Rechnung Beispielwerke 2026",
            "has_text": True,
            "pages": 2,
        }

    @workflows.activity(name="name-document")
    async def fake_name(
        text: str, model: str, naming_rules: str = ""
    ) -> dict[str, Any]:
        return naming

    @workflows.activity(name="load-naming-rules")
    async def fake_rules(folder: str, connector: str = "") -> dict[str, Any]:
        return {"rules": "", "source": None}

    @workflows.activity(name="merge-apply-pair")
    async def fake_apply(
        front_path: str,
        back_path: str,
        target_path: str,
        archive_dir: str,
        keep_original: bool = False,
        connector: str = "",
    ) -> dict[str, Any]:
        _write_calls(
            record_path,
            {
                "activity": "apply",
                "from": [front_path, back_path],
                "to": target_path,
                "keep_original": keep_original,
                "archive_dir": archive_dir,
            },
        )
        return {
            "target": target_path,
            "archive_dir": archive_dir if keep_original else None,
            "pages": 4,
        }

    return [
        fake_list,
        fake_read,
        fake_name,
        fake_rules,
        fake_apply,
    ]


async def test_pairs_default_creates_no_backup(temporal_env, tmp_path, monkeypatch):
    # Backup strategy (#60): default run replaces in place, no .originals entry.
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    naming = {
        "date": "2026-11-28",
        "title": "Rechnung Beispielwerke",
        "confidence": 0.9,
    }
    fakes = _make_fakes(record_path, naming, ["AGENTS.md"])
    async with create_test_worker(
        temporal_env, [PdfAlternatingMergeWorkflow], activities=fakes
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfAlternatingMergeWorkflow.run,
            PdfAlternatingMergeInput(
                pairs=[
                    {
                        "front": "SCANNER_INBOX/2026-11-28 A Vorderseite.pdf",
                        "back": "SCANNER_INBOX/2026-11-28 A Rueckseite.pdf",
                    }
                ],
                apply_changes=True,
            ),
            id="test-merge-pairs-default",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw

    assert result["actions"][0]["action"] == "merged"
    assert "archive" not in result["actions"][0]
    # result stays in the unified vocabulary: no control-file fields
    assert set(result) == {"applied", "actions"}
    calls = [
        json.loads(line)
        for line in Path(record_path).read_text(encoding="utf-8").splitlines()
    ]
    apply_call = next(c for c in calls if c["activity"] == "apply")
    assert apply_call["keep_original"] is False
    assert apply_call["archive_dir"] == ""


async def test_pairs_keep_original_archives_sources(
    temporal_env, tmp_path, monkeypatch
):
    # Opt-in backup: keep_original=true archives the sources under .originals.
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    naming = {
        "date": "2026-11-28",
        "title": "Rechnung Beispielwerke",
        "confidence": 0.9,
    }
    fakes = _make_fakes(record_path, naming, ["AGENTS.md"])
    async with create_test_worker(
        temporal_env, [PdfAlternatingMergeWorkflow], activities=fakes
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfAlternatingMergeWorkflow.run,
            PdfAlternatingMergeInput(
                pairs=[
                    {
                        "front": "SCANNER_INBOX/2026-11-28 A Vorderseite.pdf",
                        "back": "SCANNER_INBOX/2026-11-28 A Rueckseite.pdf",
                    }
                ],
                apply_changes=True,
                keep_original=True,
            ),
            id="test-merge-pairs-keep-original",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw

    assert result["actions"][0]["action"] == "merged"
    assert result["actions"][0]["archive"].startswith(
        "SCANNER_INBOX/.originals/pdf-alternating-merge/"
    )
    calls = [
        json.loads(line)
        for line in Path(record_path).read_text(encoding="utf-8").splitlines()
    ]
    apply_call = next(c for c in calls if c["activity"] == "apply")
    assert apply_call["keep_original"] is True
    assert apply_call["archive_dir"].startswith(
        "SCANNER_INBOX/.originals/pdf-alternating-merge/"
    )


async def test_invalid_entry_reports_error_without_writing(
    temporal_env, tmp_path, monkeypatch
):
    # A pair with a missing back path is reported as error per entry; nothing
    # is uploaded and no file is written back.
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    naming = {"date": "2026-11-28", "title": "Rechnung A", "confidence": 0.9}
    fakes = _make_fakes(record_path, naming, [])
    async with create_test_worker(
        temporal_env, [PdfAlternatingMergeWorkflow], activities=fakes
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfAlternatingMergeWorkflow.run,
            PdfAlternatingMergeInput(
                pairs=[{"front": "SCANNER_INBOX/x.pdf", "back": ""}],
                apply_changes=True,
            ),
            id="test-merge-invalid-entry",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw

    assert result["applied"] is True
    assert result["actions"][0]["action"] == "error"
    assert "back" in result["actions"][0]["error"]
    # the invalid entry fails before any activity: nothing was recorded
    assert not Path(record_path).exists()


def test_workflow_is_discovered():
    classes = workflows.discover_all_workflows_in_package("worker.workflows")
    names = [workflows.get_workflow_definition(c).name for c in classes]
    assert "pdf-alternating-merge" in names
