# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Functional tests for the odf-*-to-pdf conversion: real ODF fixtures, real LibreOffice.

Unlike the workflow tests (faked activities and faked subprocess), these tests run
the real `convert_file_inner` with the real `soffice --headless --convert-to pdf`
binary against the CC0-licensed ODF fixtures in ./fixtures. Only the connector and
HTTP I/O is faked (no network, per repo testing rules): downloads copy the fixture
file, uploads are captured to a local directory.

The tests skip when no `soffice` binary is on PATH (plain CI runners); they run in
the worker/dev image, which ships LibreOffice (deploy/docker/worker-packages).
"""

import asyncio
import io
import shutil
from pathlib import Path
from typing import Any

import pytest
from pypdf import PdfReader
from worker.workflows.odf.steps import common
from worker.workflows.odf.steps.common import convert_file_inner

FIXTURES = Path(__file__).parent / "fixtures"

pytestmark = [
    pytest.mark.skipif(
        shutil.which("soffice") is None,
        reason="libreoffice (soffice) is not installed on this runner",
    ),
    pytest.mark.integration,
]

ALL_FIXTURES = [
    "text-document.odt",
    "spreadsheet.ods",
    "presentation.odp",
    "text-template.ott",
    "spreadsheet-template.ots",
    "presentation-template.otp",
]


class _FakeIo:
    """Faked connector/HTTP layer: downloads serve the fixture, uploads are captured."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, existing_names: set[str] | None = None
    ) -> None:
        self.uploads: dict[str, bytes] = {}
        self._existing = existing_names or set()
        self._pending_target = ""

        async def fake_nc_call(nc: Any, tool: str, arguments: dict[str, Any]) -> Any:
            if tool == "files_checkout":
                return {"download_url": "https://files.example.invalid/checkout"}
            if tool == "files_upload":
                self._pending_target = arguments["path"]
                return {"upload_url": "https://files.example.invalid/upload"}
            raise AssertionError(f"unexpected tool call: {tool}")

        def fake_http_get(url: str, dest: str) -> None:
            source = FIXTURES / Path(dest).name
            shutil.copyfile(source, dest)

        def fake_http_put(url: str, src: str) -> None:
            self.uploads[self._pending_target] = Path(src).read_bytes()

        async def fake_list_names(nc: Any, folder: str) -> set[str]:
            return set(self._existing)

        from worker.workflows.util import ocr as ocr_util

        monkeypatch.setattr(ocr_util, "activity_heartbeat", lambda payload: None)
        monkeypatch.setattr(common, "nc_call", fake_nc_call)
        monkeypatch.setattr(common, "http_get", fake_http_get)
        monkeypatch.setattr(common, "http_put", fake_http_put)
        monkeypatch.setattr(common, "list_names", fake_list_names)


def _entry(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "path": f"/Docs/{name}",
        "size": (FIXTURES / name).stat().st_size,
    }


@pytest.mark.parametrize("fixture", ALL_FIXTURES)
def test_fixture_converts_to_real_pdf(
    monkeypatch: pytest.MonkeyPatch, fixture: str
) -> None:
    fake = _FakeIo(monkeypatch)
    report = asyncio.run(
        convert_file_inner(_entry(fixture), apply_changes=True, nc=object())
    )
    assert report["action"] == "converted", report
    assert report["output"] == f"/Docs/{fixture.rsplit('.', 1)[0]}.pdf"
    assert report["output"] in fake.uploads
    payload = fake.uploads[report["output"]]
    assert payload.startswith(b"%PDF-")
    assert len(PdfReader(io.BytesIO(payload)).pages) >= 1
    assert report["size_after"] == len(payload)


def test_dry_run_converts_but_uploads_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeIo(monkeypatch)
    report = asyncio.run(
        convert_file_inner(_entry("spreadsheet.ods"), apply_changes=False, nc=object())
    )
    assert report["action"] == "planned", report
    assert report["output"] == "/Docs/spreadsheet.pdf"
    assert fake.uploads == {}


def test_name_collision_gets_counter_suffix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeIo(monkeypatch, existing_names={"text-document.pdf"})
    report = asyncio.run(
        convert_file_inner(_entry("text-document.odt"), apply_changes=True, nc=object())
    )
    assert report["action"] == "converted", report
    assert report["output"] == "/Docs/text-document_2.pdf"
    assert "/Docs/text-document_2.pdf" in fake.uploads


def test_source_fixture_is_never_modified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = {name: (FIXTURES / name).read_bytes() for name in ALL_FIXTURES}
    fake = _FakeIo(monkeypatch)
    for name in ALL_FIXTURES:
        report = asyncio.run(
            convert_file_inner(_entry(name), apply_changes=True, nc=object())
        )
        assert report["action"] == "converted", (name, report)
    after = {name: (FIXTURES / name).read_bytes() for name in ALL_FIXTURES}
    assert before == after
    assert len(fake.uploads) == len(ALL_FIXTURES)


@pytest.mark.parametrize("fixture", ALL_FIXTURES)
def test_converted_report_carries_real_page_count(
    monkeypatch: pytest.MonkeyPatch, fixture: str
) -> None:
    fake = _FakeIo(monkeypatch)
    report = asyncio.run(
        convert_file_inner(_entry(fixture), apply_changes=True, nc=object())
    )
    assert report["action"] == "converted", report
    payload = fake.uploads[report["output"]]
    actual = len(PdfReader(io.BytesIO(payload)).pages)
    assert report["pages"] == actual
    assert actual >= 1


def test_expected_pages_match_converts_and_mismatch_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeIo(monkeypatch)
    entry = _entry("text-document.odt")
    baseline = asyncio.run(convert_file_inner(entry, apply_changes=True, nc=object()))
    assert baseline["action"] == "converted", baseline
    pages = baseline["pages"]

    ok = asyncio.run(
        convert_file_inner(entry, apply_changes=True, nc=object(), expected_pages=pages)
    )
    assert ok["action"] == "converted", ok
    assert ok["pages"] == pages

    uploads_before = dict(fake.uploads)
    bad = asyncio.run(
        convert_file_inner(
            entry, apply_changes=True, nc=object(), expected_pages=pages + 1
        )
    )
    assert bad["action"] == "error"
    assert bad["error_kind"] == "page_count_mismatch"
    assert bad["expected_pages"] == pages + 1
    assert bad["pages"] == pages
    assert fake.uploads == uploads_before


def test_expected_pages_map_by_basename(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeIo(monkeypatch)
    entry = _entry("text-document.odt")
    baseline = asyncio.run(convert_file_inner(entry, apply_changes=True, nc=object()))
    pages = baseline["pages"]
    report = asyncio.run(
        convert_file_inner(
            entry,
            apply_changes=True,
            nc=object(),
            expected_pages={"text-document.odt": pages},
        )
    )
    assert report["action"] == "converted", report
    assert report["pages"] == pages
    assert len(fake.uploads) == 2
