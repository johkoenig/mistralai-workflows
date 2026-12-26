# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the odf page-count reporting and the expected_pages assertion (#215)
and the structured errors list of the odf run report (#216)."""

import asyncio
import shutil
import zipfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pydantic
import pytest
from worker.workflows.odf.steps import common
from worker.workflows.odf.steps.common import (
    OdfConvertInput,
    convert_file_inner,
    resolve_expected_pages,
    run_conversion,
)

pytestmark = pytest.mark.unit

INSTALLED = {"Liberation Sans", "Liberation Serif", "DejaVu Sans"}

CONTENT_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
    xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
  <office:automatic-styles>
    <style:style style:name="P1" style:family="paragraph">
      <style:text-properties style:font-name="Liberation Serif"/>
    </style:style>
  </office:automatic-styles>
  <office:body><text:p>hello</text:p></office:body>
</office:document-content>
"""

STYLES_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0">
  <office:styles>
    <style:default-style style:family="paragraph">
      <style:text-properties style:font-name="Liberation Sans"/>
    </style:default-style>
  </office:styles>
</office:document-styles>
"""


def _make_odf(path: Path, name: str = "doc.odt") -> Path:
    target = path / name
    with zipfile.ZipFile(target, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        archive.writestr("content.xml", CONTENT_XML)
        archive.writestr("styles.xml", STYLES_XML)
    return target


def _write_pdf(out_path: str, pages: int = 1) -> None:
    """Writes a real, pypdf-parseable PDF with the given number of blank pages."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    with open(out_path, "wb") as handle:
        writer.write(handle)


class _PagesFakeIo:
    """Faked connector/HTTP/soffice layer: conversion yields a real N-page PDF."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, odf_path: Path, pages: int = 1
    ) -> None:
        self.uploads: dict[str, bytes] = {}
        self._pending_target = ""
        self.pages = pages

        async def fake_nc_call(nc: Any, tool: str, arguments: dict[str, Any]) -> Any:
            if tool == "files_checkout":
                return {"download_url": "https://files.example.invalid/checkout"}
            if tool == "files_upload":
                self._pending_target = arguments["path"]
                return {"upload_url": "https://files.example.invalid/upload"}
            raise AssertionError(f"unexpected tool call: {tool}")

        def fake_http_get(url: str, dest: str) -> None:
            shutil.copyfile(odf_path, dest)

        def fake_http_put(url: str, src: str) -> None:
            self.uploads[self._pending_target] = Path(src).read_bytes()

        async def fake_list_names(nc: Any, folder: str) -> set[str]:
            return set()

        async def fake_run_soffice(
            command: list[str], out_path: str, base: str = "", timeout_s: int = 0
        ) -> dict[str, Any]:
            _write_pdf(out_path, self.pages)
            return {"ok": True, "error": None}

        from worker.workflows.util import ocr as ocr_util

        monkeypatch.setattr(ocr_util, "activity_heartbeat", lambda payload: None)
        monkeypatch.setattr(common, "nc_call", fake_nc_call)
        monkeypatch.setattr(common, "http_get", fake_http_get)
        monkeypatch.setattr(common, "http_put", fake_http_put)
        monkeypatch.setattr(common, "list_names", fake_list_names)
        monkeypatch.setattr(common, "run_soffice", fake_run_soffice)
        monkeypatch.setattr(common, "list_installed_fonts", lambda: set(INSTALLED))
        monkeypatch.setattr(
            common,
            "families_covering_codepoint",
            lambda codepoint: set(INSTALLED) if 0x20 <= codepoint <= 0x7E else set(),
        )


def _entry(name: str = "doc.odt") -> dict[str, Any]:
    return {"name": name, "path": f"/Docs/{name}", "size": 1234}


def test_resolve_expected_pages_semantics() -> None:
    assert resolve_expected_pages(None, "doc.odt") == (None, None)
    assert resolve_expected_pages(1, "doc.odt") == (1, None)
    assert resolve_expected_pages({"doc.odt": 3}, "doc.odt") == (3, None)
    assert resolve_expected_pages({"other.odt": 3}, "doc.odt") == (None, None)
    assert resolve_expected_pages(True, "doc.odt")[0] is None
    assert resolve_expected_pages(0, "doc.odt")[1] is not None
    assert resolve_expected_pages({"doc.odt": 0}, "doc.odt")[1] is not None
    bad: Any = "x"
    assert resolve_expected_pages(bad, "doc.odt")[1] is not None


def test_input_validates_expected_pages() -> None:
    assert OdfConvertInput(target_path="/D").expected_pages is None
    assert OdfConvertInput(target_path="/D", expected_pages=2).expected_pages == 2
    assert OdfConvertInput(
        target_path="/D", expected_pages={"a.odt": 1}
    ).expected_pages == {"a.odt": 1}
    for bad_value in (
        0,
        -1,
        True,
        {"a.odt": 0},
        {"a.odt": True},
        {"": 1},
        {"a.odt": "2"},
        "2",
    ):
        bad: Any = bad_value
        with pytest.raises(pydantic.ValidationError):
            OdfConvertInput(target_path="/D", expected_pages=bad)


def test_converted_report_carries_pages(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    odf = _make_odf(tmp_path)
    fake = _PagesFakeIo(monkeypatch, odf, pages=1)
    report = asyncio.run(convert_file_inner(_entry(), True, object()))
    assert report["action"] == "converted", report
    assert report["pages"] == 1
    assert "/Docs/doc.pdf" in fake.uploads


def test_expected_pages_match_converts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    odf = _make_odf(tmp_path)
    fake = _PagesFakeIo(monkeypatch, odf, pages=2)
    report = asyncio.run(convert_file_inner(_entry(), True, object(), expected_pages=2))
    assert report["action"] == "converted", report
    assert report["pages"] == 2
    assert "/Docs/doc.pdf" in fake.uploads


def test_expected_pages_mismatch_fails_closed_without_upload(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    odf = _make_odf(tmp_path)
    fake = _PagesFakeIo(monkeypatch, odf, pages=2)
    report = asyncio.run(convert_file_inner(_entry(), True, object(), expected_pages=1))
    assert report["action"] == "error"
    assert report["error_kind"] == "page_count_mismatch"
    assert report["expected_pages"] == 1
    assert report["pages"] == 2
    assert "page_count_mismatch" in report["error"]
    assert "expected 1" in report["error"] and "produced 2" in report["error"]
    assert fake.uploads == {}


def test_expected_pages_map_lookup_by_basename(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    odf = _make_odf(tmp_path, name="letter.odt")
    fake = _PagesFakeIo(monkeypatch, odf, pages=3)
    report = asyncio.run(
        convert_file_inner(
            _entry("letter.odt"), True, object(), expected_pages={"letter.odt": 3}
        )
    )
    assert report["action"] == "converted", report
    assert report["pages"] == 3
    report = asyncio.run(
        convert_file_inner(
            _entry("letter.odt"), True, object(), expected_pages={"letter.odt": 1}
        )
    )
    assert report["action"] == "error"
    assert report["error_kind"] == "page_count_mismatch"
    assert list(fake.uploads) == ["/Docs/letter.pdf"]


def test_dry_run_reports_pages_and_planned(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    odf = _make_odf(tmp_path)
    fake = _PagesFakeIo(monkeypatch, odf, pages=4)
    report = asyncio.run(
        convert_file_inner(_entry(), False, object(), expected_pages=4)
    )
    assert report["action"] == "planned", report
    assert report["pages"] == 4
    assert fake.uploads == {}


def test_dry_run_page_mismatch_also_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    odf = _make_odf(tmp_path)
    fake = _PagesFakeIo(monkeypatch, odf, pages=2)
    report = asyncio.run(
        convert_file_inner(_entry(), False, object(), expected_pages=1)
    )
    assert report["action"] == "error"
    assert report["error_kind"] == "page_count_mismatch"
    assert fake.uploads == {}


def test_source_is_never_modified_on_page_mismatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    odf = _make_odf(tmp_path)
    before = odf.read_bytes()
    _PagesFakeIo(monkeypatch, odf, pages=2)
    report = asyncio.run(convert_file_inner(_entry(), True, object(), expected_pages=1))
    assert report["action"] == "error"
    assert odf.read_bytes() == before


async def _fake_run_conversion(
    monkeypatch: pytest.MonkeyPatch,
    files: list[dict[str, Any]],
    reports: dict[str, dict[str, Any]],
    expected_pages: int | dict[str, int] | None = None,
) -> dict[str, Any]:
    async def fake_list(
        target_path: str, recursive: bool, connector: str = "", format: str = "text"
    ) -> dict[str, Any]:
        return {
            "kind": "folder",
            "files": files,
            "total": len(files),
            "truncated": False,
        }

    async def fake_convert(
        entry: dict[str, Any],
        apply_changes: bool,
        connector: str = "",
        substitute_missing_fonts: dict[str, str] | None = None,
        replace_missing_glyphs: dict[str, str] | None = None,
        expected_pages: int | dict[str, int] | None = None,
    ) -> dict[str, Any]:
        return reports[entry["path"]]

    monkeypatch.setattr(common, "list_targets", fake_list)
    monkeypatch.setattr(common, "convert_file", fake_convert)
    return await run_conversion(
        "/D", False, True, "", "text", expected_pages=expected_pages
    )


def test_run_report_aggregates_errors_list(monkeypatch: pytest.MonkeyPatch) -> None:
    files = [
        {"name": "a.odt", "path": "/D/a.odt", "size": 1},
        {"name": "b.odt", "path": "/D/b.odt", "size": 1},
    ]
    reports = {
        "/D/a.odt": {"path": "/D/a.odt", "action": "converted", "pages": 1},
        "/D/b.odt": {
            "path": "/D/b.odt",
            "action": "error",
            "error_kind": "page_count_mismatch",
            "error": "page_count_mismatch: expected 1 page(s), conversion produced 2",
            "expected_pages": 1,
            "pages": 2,
        },
    }
    result = asyncio.run(_fake_run_conversion(monkeypatch, files, reports, 1))
    assert result["errors"] == [reports["/D/b.odt"]]
    assert len(result["actions"]) == 2


def test_run_report_errors_empty_when_all_faithful(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    files = [{"name": "a.odt", "path": "/D/a.odt", "size": 1}]
    reports = {"/D/a.odt": {"path": "/D/a.odt", "action": "converted", "pages": 1}}
    result = asyncio.run(_fake_run_conversion(monkeypatch, files, reports))
    assert result["errors"] == []


def test_run_rejects_expected_pages_map_with_unknown_basenames(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    files = [{"name": "a.odt", "path": "/D/a.odt", "size": 1}]
    result = asyncio.run(
        _fake_run_conversion(monkeypatch, files, {}, expected_pages={"zzz.odt": 1})
    )
    assert result["kind"] == "error"
    assert result["actions"] == []
    assert result["errors"] == []
    assert "invalid expected_pages" in result["error"]
    assert "zzz.odt" in result["error"]


def test_traversal_name_stays_confined_to_workdir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A connector-listed name with path segments must not escape the workdir (#236)."""
    odf = _make_odf(tmp_path)
    _PagesFakeIo(monkeypatch, odf, pages=1)
    dests: list[str] = []
    out_paths: list[str] = []
    fake_get: Callable[[str, str], None] = getattr(common, "http_get")
    fake_run: Callable[..., Awaitable[dict[str, Any]]] = getattr(common, "run_soffice")

    def recording_get(url: str, dest: str) -> None:
        dests.append(dest)
        fake_get(url, dest)

    async def recording_run(
        command: list[str], out_path: str, base: str = "", timeout_s: int = 0
    ) -> dict[str, Any]:
        out_paths.append(out_path)
        return await fake_run(command, out_path, base=base, timeout_s=timeout_s)

    monkeypatch.setattr(common, "http_get", recording_get)
    monkeypatch.setattr(common, "run_soffice", recording_run)

    entry = {"name": "../escape.odt", "path": "/Docs/../escape.odt", "size": 1234}
    report = asyncio.run(convert_file_inner(entry, True, object()))

    assert report["action"] == "converted", report
    (dest,) = dests
    assert Path(dest).name == "escape.odt"
    assert Path(dest).parent.name.startswith("odfconvert-")
    (out_path,) = out_paths
    assert Path(out_path).name == "escape.pdf"
    assert Path(out_path).parent.name == "out"
    assert Path(out_path).parent.parent.name.startswith("odfconvert-")
