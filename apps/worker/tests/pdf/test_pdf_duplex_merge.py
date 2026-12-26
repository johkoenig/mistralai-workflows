# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the pdf-duplex-merge workflow: pairs input and full runs with faked activities."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from worker.workflows.pdf.steps.pdf_duplex_merge import (
    PdfDuplexMergeInput,
    PdfDuplexMergeWorkflow,
    entry_error,
)

pytestmark = pytest.mark.integration


def test_entry_error_validates_paths() -> None:
    assert entry_error({"front": "/x/a.pdf", "back": "/x/b.pdf"}) is None
    assert entry_error({"front": "/x/a.pdf"}) is not None
    assert entry_error({"back": "/x/b.pdf"}) is not None
    assert entry_error(["nope"]) is not None
    assert entry_error({"front": "/x/a.txt", "back": "/x/b.pdf"}) is not None
    assert entry_error({}) is not None


def _write_calls(record_path: str, entry: dict[str, Any]) -> None:
    with open(record_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def _make_fakes(
    record_path: str,
    folder_names: list[str],
    pair_error: str | None = None,
) -> list[Any]:
    @workflows.activity(name="duplex-list-folder-names")
    async def fake_list(folder_path: str, connector: str = "") -> list[str]:
        return list(folder_names)

    @workflows.activity(name="duplex-check-pair-pages")
    async def fake_check(front_path: str, back_path: str, connector: str = "") -> int:
        _write_calls(
            record_path,
            {"activity": "check-pages", "front": front_path, "back": back_path},
        )
        if pair_error:
            raise ValueError(pair_error)
        return 2

    # tripwires: the merge step must never call an LLM naming or AGENTS.md rules
    # activity anymore (issue #100) - a call would land in the record and fail
    # the assertions below
    @workflows.activity(name="name-document")
    async def fake_name(
        text: str, model: str, naming_rules: str = ""
    ) -> dict[str, Any]:
        _write_calls(record_path, {"activity": "name-document"})
        return {"date": None, "title": "AI NAME", "confidence": 1.0}

    @workflows.activity(name="load-naming-rules")
    async def fake_rules(folder: str, connector: str = "") -> dict[str, Any]:
        _write_calls(record_path, {"activity": "rules", "folder": folder})
        return {"rules": "FAKE_RULES", "source": None}

    @workflows.activity(name="duplex-apply-pair")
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
            "trashed": (
                []
                if keep_original
                else [
                    f"{front_path.rsplit('/', 1)[0]}/.trashbin/{front_path.rsplit('/', 1)[-1]}",
                    f"{back_path.rsplit('/', 1)[0]}/.trashbin/{back_path.rsplit('/', 1)[-1]}",
                ]
            ),
            "pages": 4,
        }

    return [
        fake_list,
        fake_check,
        fake_name,
        fake_rules,
        fake_apply,
    ]


def _read_calls(record_path: str) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in Path(record_path).read_text(encoding="utf-8").splitlines()
    ]


async def test_pairs_default_creates_no_backup(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Backup strategy (#60): default run replaces in place, no .originals entry.
    # Naming is deterministic (#100): no title -> "<front stem>_merged.pdf".
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    fakes = _make_fakes(record_path, ["AGENTS.md"])
    async with create_test_worker(
        temporal_env, [PdfDuplexMergeWorkflow], activities=fakes
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfDuplexMergeWorkflow.run,
            PdfDuplexMergeInput(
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
    assert result["actions"][0]["output"] == (
        "SCANNER_INBOX/2026-11-28 A Vorderseite_merged.pdf"
    )
    assert "archive" not in result["actions"][0]
    # keep_original=false (default): sources moved to the trashbin, never deleted
    assert result["actions"][0]["trashed"] == [
        "SCANNER_INBOX/.trashbin/2026-11-28 A Vorderseite.pdf",
        "SCANNER_INBOX/.trashbin/2026-11-28 A Rueckseite.pdf",
    ]
    # result stays in the unified vocabulary: no control-file fields
    assert set(result) == {"target", "kind", "applied", "actions"}
    calls = _read_calls(record_path)
    apply_call = next(c for c in calls if c["activity"] == "apply")
    assert apply_call["keep_original"] is False
    assert apply_call["archive_dir"] == ""
    assert apply_call["to"] == "SCANNER_INBOX/2026-11-28 A Vorderseite_merged.pdf"
    # no LLM naming and no AGENTS.md load anywhere (issue #100)
    assert not [c for c in calls if c["activity"] in ("name-document", "rules")]


async def test_pairs_keep_original_archives_sources(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Opt-in backup: keep_original=true archives the sources under .originals.
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    fakes = _make_fakes(record_path, ["AGENTS.md"])
    async with create_test_worker(
        temporal_env, [PdfDuplexMergeWorkflow], activities=fakes
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfDuplexMergeWorkflow.run,
            PdfDuplexMergeInput(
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
        "SCANNER_INBOX/.originals/pdf-duplex-merge/"
    )
    # archive subfolder is named after the deterministic target (#100)
    assert result["actions"][0]["archive"] == (
        "SCANNER_INBOX/.originals/pdf-duplex-merge/2026-11-28 A Vorderseite_merged"
    )
    calls = _read_calls(record_path)
    apply_call = next(c for c in calls if c["activity"] == "apply")
    assert apply_call["keep_original"] is True
    assert apply_call["archive_dir"] == (
        "SCANNER_INBOX/.originals/pdf-duplex-merge/2026-11-28 A Vorderseite_merged"
    )


async def test_invalid_entry_reports_error_without_writing(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A pair with a missing back path is reported as error per entry; nothing
    # is uploaded and no file is written back.
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    fakes = _make_fakes(record_path, [])
    async with create_test_worker(
        temporal_env, [PdfDuplexMergeWorkflow], activities=fakes
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfDuplexMergeWorkflow.run,
            PdfDuplexMergeInput(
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


async def _run_merge(
    temporal_env: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pairs: list[dict[str, Any]],
    folder_names: list[str],
    apply_changes: bool = True,
    pair_error: str | None = None,
) -> tuple[Any, list[dict[str, Any]]]:
    record_path = str(tmp_path / "calls.jsonl")
    monkeypatch.setenv("MERGE_TEST_CALLS", record_path)
    fakes = _make_fakes(record_path, folder_names, pair_error)
    async with create_test_worker(
        temporal_env, [PdfDuplexMergeWorkflow], activities=fakes
    ):
        raw = await temporal_env.client.execute_workflow(
            PdfDuplexMergeWorkflow.run,
            PdfDuplexMergeInput(pairs=pairs, apply_changes=apply_changes),
            id=f"test-merge-{uuid4().hex[:8]}",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw
    calls = _read_calls(record_path) if Path(record_path).exists() else []
    return result, calls


async def test_no_title_uses_front_stem_merged(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # deterministic naming without title (#100): <front stem>_merged.pdf
    result, calls = await _run_merge(
        temporal_env,
        tmp_path,
        monkeypatch,
        [{"front": "/in/Scan 0042 Front.pdf", "back": "/in/Scan 0042 Back.pdf"}],
        [],
    )
    assert result["actions"][0]["output"] == "/in/Scan 0042 Front_merged.pdf"
    assert not [c for c in calls if c["activity"] in ("name-document", "rules")]


async def test_name_collision_gets_counter_suffix(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # an existing <front stem>_merged.pdf is never overwritten: _2, _3, ...
    result, _ = await _run_merge(
        temporal_env,
        tmp_path,
        monkeypatch,
        [{"front": "/in/Scan.pdf", "back": "/in/Scan Back.pdf"}],
        ["Scan_merged.pdf", "Scan_merged_2.pdf"],
    )
    assert result["actions"][0]["output"] == "/in/Scan_merged_3.pdf"


async def test_explicit_title_wins_and_is_sanitized(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # explicit title -> <sanitize_title(title)>.pdf; path chars are stripped
    result, calls = await _run_merge(
        temporal_env,
        tmp_path,
        monkeypatch,
        [
            {
                "front": "/in/Scan.pdf",
                "back": "/in/Scan Back.pdf",
                "title": "2026-11-28 Rechnung: A/B.pdf",
            }
        ],
        [],
    )
    assert result["actions"][0]["output"] == "/in/2026-11-28 Rechnung A B.pdf"
    assert not [c for c in calls if c["activity"] in ("name-document", "rules")]


async def test_page_count_mismatch_is_error_entry(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # front/back with different page counts: per-entry error, nothing uploaded
    result, calls = await _run_merge(
        temporal_env,
        tmp_path,
        monkeypatch,
        [{"front": "/in/A.pdf", "back": "/in/B.pdf"}],
        [],
        pair_error="page count mismatch: front 2, back 3",
    )
    assert result["actions"][0]["action"] == "error"
    # the activity failure surfaces as the entry's error (Temporal wraps the
    # exception message, so only assert that an error is reported)
    assert result["actions"][0]["error"]
    assert not [c for c in calls if c["activity"] == "apply"]


async def test_dry_run_plans_deterministic_name(temporal_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result, calls = await _run_merge(
        temporal_env,
        tmp_path,
        monkeypatch,
        [{"front": "/in/Scan.pdf", "back": "/in/Scan Back.pdf"}],
        [],
        apply_changes=False,
    )
    assert result["applied"] is False
    assert result["actions"][0]["action"] == "planned"
    assert result["actions"][0]["output"] == "/in/Scan_merged.pdf"
    assert not [c for c in calls if c["activity"] == "apply"]


def test_workflow_is_discovered() -> None:
    classes = workflows.discover_all_workflows_in_package("worker.workflows.pdf")
    names = [workflows.get_workflow_definition(c).name for c in classes]
    assert "pdf-duplex-merge" in names
