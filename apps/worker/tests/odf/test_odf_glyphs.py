# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the odf glyph coverage check (#214): run extraction, fc-list charset
coverage, strict replace_missing_glyphs validation, working-copy rewrite, and the
convert flow with the CC0 fixtures."""

import asyncio
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pytest
from worker.workflows.odf.steps import common
from worker.workflows.odf.steps.common import convert_file_inner
from worker.workflows.util.glyphs import (
    apply_glyph_substitutions,
    extract_text_runs_from_odf,
    find_missing_glyphs,
    is_trivial_character,
    normalize_glyph_token,
    validate_glyph_substitution_map,
)

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).parent / "fixtures"

ARROW = "\U0001f784"  # BLACK RIGHTWARDS FEATHERED ARROW, no glyph in Arial
BULLET = "\u2022"  # BULLET, present in Arial

INSTALLED = {"Arial", "Liberation Sans"}


def fake_coverage(codepoint: int) -> set[str]:
    """Faked fc-list charset result: Arial covers ASCII and the bullet only."""
    if 0x20 <= codepoint <= 0x7E or codepoint == 0x2022:
        return {"Arial"}
    return set()


def test_is_trivial_character() -> None:
    assert is_trivial_character(" ")
    assert is_trivial_character("\n")
    assert is_trivial_character("\t")
    assert is_trivial_character("\x00")
    assert is_trivial_character("\u200d")  # zero-width joiner (Cf)
    assert not is_trivial_character("a")
    assert not is_trivial_character(ARROW)


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        (ARROW, (ARROW, 0x1F784)),
        ("U+1F784", (ARROW, 0x1F784)),
        ("u+2022", (BULLET, 0x2022)),
        (BULLET, (BULLET, 0x2022)),
        ("not-a-char", None),
        ("U+12", None),
        ("", None),
        (None, None),
        (123, None),
    ],
)
def test_normalize_glyph_token(
    token: object, expected: tuple[str, int] | None
) -> None:
    assert normalize_glyph_token(token) == expected


@pytest.mark.parametrize(
    "fixture",
    [
        "text-missing-glyph.odt",
        "spreadsheet-missing-glyph.ods",
        "presentation-missing-glyph.odp",
    ],
)
def test_extract_text_runs_fixtures_resolve_arial(fixture: str) -> None:
    runs = extract_text_runs_from_odf(str(FIXTURES / fixture))
    assert (ARROW, "Arial") in runs


def test_extract_text_runs_covered_fixture() -> None:
    runs = extract_text_runs_from_odf(str(FIXTURES / "text-covered-glyph.odt"))
    assert (BULLET, "Arial") in runs


def test_extract_text_runs_span_overrides_paragraph_style(tmp_path: Path) -> None:
    content = b"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
    xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
  <office:automatic-styles>
    <style:style style:name="P1" style:family="paragraph">
      <style:text-properties style:font-name="Arial"/>
    </style:style>
    <style:style style:name="T1" style:family="text">
      <style:text-properties style:font-name="Liberation Sans"/>
    </style:style>
  </office:automatic-styles>
  <office:body><office:text>
    <text:p text:style-name="P1">plain <text:span text:style-name="T1">spanned</text:span> tail</text:p>
  </office:text></office:body>
</office:document-content>
"""
    target = tmp_path / "doc.odt"
    with zipfile.ZipFile(target, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        archive.writestr("content.xml", content)
    runs = extract_text_runs_from_odf(str(target))
    assert ("plain ", "Arial") in runs
    assert ("spanned", "Liberation Sans") in runs
    assert (" tail", "Arial") in runs


def test_find_missing_glyphs_reports_character_codepoint_font() -> None:
    missing = find_missing_glyphs(
        str(FIXTURES / "text-missing-glyph.odt"), coverage=fake_coverage
    )
    assert missing == [{"character": ARROW, "codepoint": "U+1F784", "font": "Arial"}]


def test_find_missing_glyphs_covered_document_is_empty() -> None:
    assert (
        find_missing_glyphs(
            str(FIXTURES / "text-covered-glyph.odt"), coverage=fake_coverage
        )
        == []
    )


def test_find_missing_glyphs_covers_all_odf_variants() -> None:
    for fixture in (
        "spreadsheet-missing-glyph.ods",
        "presentation-missing-glyph.odp",
    ):
        missing = find_missing_glyphs(str(FIXTURES / fixture), coverage=fake_coverage)
        assert missing == [
            {"character": ARROW, "codepoint": "U+1F784", "font": "Arial"}
        ]


MISSING = [{"character": ARROW, "codepoint": "U+1F784", "font": "Arial"}]


def test_validate_glyph_map_accepts_exact_cover() -> None:
    errors = validate_glyph_substitution_map(
        {"U+1F784": "U+2022"}, MISSING, coverage=fake_coverage
    )
    assert errors == []
    errors = validate_glyph_substitution_map(
        {ARROW: BULLET}, MISSING, coverage=fake_coverage
    )
    assert errors == []


@pytest.mark.parametrize(
    ("mapping", "fragment"),
    [
        ({"U+1F784": ARROW}, "self-substitution"),
        ({"U+1F784": "U+1F600"}, "no glyph in the effective font"),
        ({"U+2022": "U+2023"}, "not a missing glyph of this document"),
        ({"xy": "U+2022"}, "malformed entry"),
        ({}, "not covered by the map"),
    ],
)
def test_validate_glyph_map_rejects_invalid_entries(
    mapping: dict[str, str], fragment: str
) -> None:
    errors = validate_glyph_substitution_map(mapping, MISSING, coverage=fake_coverage)
    assert errors, mapping
    assert any(fragment in error for error in errors), errors


def test_apply_glyph_substitutions_rewrites_working_copy(tmp_path: Path) -> None:
    source = FIXTURES / "text-missing-glyph.odt"
    target = tmp_path / "doc.odt"
    shutil.copyfile(source, target)
    before = target.read_bytes()
    substitutions = apply_glyph_substitutions(str(target), {"U+1F784": "U+2022"})
    assert substitutions == [
        {
            "character": ARROW,
            "codepoint": "U+1F784",
            "replacement": BULLET,
            "replacement_codepoint": "U+2022",
        }
    ]
    assert find_missing_glyphs(str(target), coverage=fake_coverage) == []
    with zipfile.ZipFile(target) as archive:
        assert archive.read("mimetype") == b"application/vnd.oasis.opendocument.text"
    assert target.read_bytes() != before
    assert source.read_bytes() != target.read_bytes()


def _write_pdf(out_path: str, pages: int = 1) -> None:
    """Writes a real, pypdf-parseable PDF with the given number of blank pages."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    with open(out_path, "wb") as handle:
        writer.write(handle)


class _GlyphFakeIo:
    """Faked connector/HTTP/soffice layer for the glyph flow of convert_file_inner."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        installed: set[str],
        odf_path: Path,
        pages: int = 1,
    ) -> None:
        self.pages = pages
        self.uploads: dict[str, bytes] = {}
        self._pending_target = ""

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
        monkeypatch.setattr(common, "list_installed_fonts", lambda: set(installed))
        monkeypatch.setattr(common, "families_covering_codepoint", fake_coverage)


def _entry(name: str) -> dict[str, Any]:
    return {"name": name, "path": f"/Docs/{name}", "size": 1234}


def test_convert_fails_closed_on_missing_glyph_without_map(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = _GlyphFakeIo(monkeypatch, INSTALLED, FIXTURES / "text-missing-glyph.odt")
    report = asyncio.run(
        convert_file_inner(_entry("text-missing-glyph.odt"), True, object())
    )
    assert report["action"] == "error"
    assert "missing glyphs" in report["error"]
    assert report["missing_glyphs"] == [
        {"character": ARROW, "codepoint": "U+1F784", "font": "Arial"}
    ]
    assert "U+1F784" in report["error"] and "Arial" in report["error"]
    assert fake.uploads == {}


def test_convert_with_replace_map_reports_glyph_substitutions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = FIXTURES / "text-missing-glyph.odt"
    original_bytes = source.read_bytes()
    fake = _GlyphFakeIo(monkeypatch, INSTALLED, source)
    report = asyncio.run(
        convert_file_inner(
            _entry("text-missing-glyph.odt"),
            True,
            object(),
            replace_missing_glyphs={"U+1F784": "U+2022"},
        )
    )
    assert report["action"] == "converted", report
    assert report["glyph_substitutions"] == [
        {
            "character": ARROW,
            "codepoint": "U+1F784",
            "replacement": BULLET,
            "replacement_codepoint": "U+2022",
        }
    ]
    assert "/Docs/text-missing-glyph.pdf" in fake.uploads
    assert source.read_bytes() == original_bytes


def test_convert_covered_document_has_empty_glyph_substitutions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = _GlyphFakeIo(monkeypatch, INSTALLED, FIXTURES / "text-covered-glyph.odt")
    report = asyncio.run(
        convert_file_inner(_entry("text-covered-glyph.odt"), True, object())
    )
    assert report["action"] == "converted", report
    assert report["glyph_substitutions"] == []
    assert "/Docs/text-covered-glyph.pdf" in fake.uploads


def test_convert_rejects_invalid_glyph_map_before_conversion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = _GlyphFakeIo(monkeypatch, INSTALLED, FIXTURES / "text-missing-glyph.odt")
    report = asyncio.run(
        convert_file_inner(
            _entry("text-missing-glyph.odt"),
            True,
            object(),
            replace_missing_glyphs={"U+1F784": "U+1F600"},
        )
    )
    assert report["action"] == "error"
    assert "invalid replace_missing_glyphs" in report["error"]
    assert fake.uploads == {}


def test_input_schema_documents_glyph_map_default() -> None:
    from worker.workflows.odf.steps.common import OdfConvertInput

    schema = OdfConvertInput.model_json_schema()["properties"]
    assert schema["replace_missing_glyphs"]["type"] == "object"
    assert OdfConvertInput(target_path="/D").replace_missing_glyphs == {}
