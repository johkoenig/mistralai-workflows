# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the odf font handling (#197): inventory parsing, ODF font extraction,
strict substitution-map validation, working-copy rewrite, and the convert flow."""

import asyncio
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pytest
from worker.workflows.odf.steps import common
from worker.workflows.odf.steps.common import convert_file_inner
from worker.workflows.util.fonts import (
    apply_font_substitutions,
    parse_fc_list_families,
    requested_fonts_from_odf,
    validate_substitution_map,
)

pytestmark = pytest.mark.unit

INSTALLED = {"Liberation Sans", "Liberation Serif", "Carlito", "DejaVu Sans", "Selawik"}

CONTENT_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
    xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
  <office:automatic-styles>
    <style:style style:name="P1" style:family="paragraph">
      <style:text-properties style:font-name="FancyMissing" style:font-name-asian="Noto Sans CJK"/>
    </style:style>
  </office:automatic-styles>
  <office:body><text:p>hello</text:p></office:body>
</office:document-content>
"""

STYLES_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0">
  <office:font-face-decls>
    <style:font-face style:name="Liberation Sans" svg:font-family="Liberation Sans"
        xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"/>
    <style:font-face style:name="FancyMissing" svg:font-family="FancyMissing"
        xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"/>
  </office:font-face-decls>
  <office:styles>
    <style:default-style style:family="paragraph">
      <style:text-properties style:font-name="Liberation Serif" style:font-name-complex="Carlito"/>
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


def test_parse_fc_list_families() -> None:
    output = (
        "Liberation Sans,Liberation Sans Narrow\n"
        '"DejaVu Sans",DejaVu Sans Condensed\n'
        "Selawik\n"
        "\n"
    )
    assert parse_fc_list_families(output) == {
        "Liberation Sans",
        "Liberation Sans Narrow",
        "DejaVu Sans",
        "DejaVu Sans Condensed",
        "Selawik",
    }


def test_requested_fonts_from_odf_covers_all_font_name_attributes(
    tmp_path: Path,
) -> None:
    odf = _make_odf(tmp_path)
    assert requested_fonts_from_odf(str(odf)) == {
        "FancyMissing",
        "Noto Sans CJK",
        "Liberation Serif",
        "Carlito",
    }


def test_validate_map_accepts_exact_cover() -> None:
    errors = validate_substitution_map(
        {"FancyMissing": "Liberation Sans", "Noto Sans CJK": "Selawik"},
        requested={"FancyMissing", "Noto Sans CJK", "Liberation Serif"},
        installed=INSTALLED,
    )
    assert errors == []


@pytest.mark.parametrize(
    ("mapping", "fragment"),
    [
        ({"Liberation Serif": "Carlito"}, "installed in the image"),
        ({"FancyMissing": "NotInstalled"}, "not installed in the image"),
        ({"FancyMissing": "FancyMissing"}, "self-substitution"),
        ({"Unrelated": "Carlito"}, "not requested by this document"),
        ({"FancyMissing": ""}, "non-empty strings"),
        ({"FancyMissing": "Carlito"}, "not covered by the map"),
    ],
)
def test_validate_map_rejects_invalid_entries(
    mapping: dict[str, str], fragment: str
) -> None:
    requested = {"FancyMissing", "Noto Sans CJK", "Liberation Serif"}
    errors = validate_substitution_map(mapping, requested, INSTALLED)
    assert errors, mapping
    assert any(fragment in error for error in errors), errors


def test_apply_font_substitutions_rewrites_working_copy_only(
    tmp_path: Path,
) -> None:
    odf = _make_odf(tmp_path)
    before = odf.read_bytes()
    substitutions = apply_font_substitutions(
        str(odf), {"FancyMissing": "Liberation Sans", "Noto Sans CJK": "Selawik"}
    )
    assert substitutions == [
        {"requested": "FancyMissing", "replacement": "Liberation Sans"},
        {"requested": "Noto Sans CJK", "replacement": "Selawik"},
    ]
    after = requested_fonts_from_odf(str(odf))
    assert "FancyMissing" not in after
    assert "Noto Sans CJK" not in after
    assert {"Liberation Sans", "Selawik", "Liberation Serif", "Carlito"} <= after
    with zipfile.ZipFile(odf) as archive:
        assert archive.read("mimetype") == b"application/vnd.oasis.opendocument.text"
    assert odf.read_bytes() != before


def _write_pdf(out_path: str, pages: int = 1) -> None:
    """Writes a real, pypdf-parseable PDF with the given number of blank pages."""
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    with open(out_path, "wb") as handle:
        writer.write(handle)


class _FontFakeIo:
    """Faked connector/HTTP/soffice layer for the font flow of convert_file_inner."""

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
        # glyph coverage (#214): the font fixtures use only ASCII text, which the
        # installed fake fonts cover
        monkeypatch.setattr(
            common,
            "families_covering_codepoint",
            lambda codepoint: set(installed) if 0x20 <= codepoint <= 0x7E else set(),
        )


def _entry(name: str = "doc.odt") -> dict[str, Any]:
    return {"name": name, "path": f"/Docs/{name}", "size": 1234}


def test_convert_fails_with_missing_font_list_without_map(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    odf = _make_odf(tmp_path)
    fake = _FontFakeIo(monkeypatch, INSTALLED, odf)
    report = asyncio.run(convert_file_inner(_entry(), True, object()))
    assert report["action"] == "error"
    assert report["missing_fonts"] == ["FancyMissing", "Noto Sans CJK"]
    assert "FancyMissing" in report["error"]
    assert fake.uploads == {}


def test_convert_with_valid_map_reports_substitutions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    odf = _make_odf(tmp_path)
    original_bytes = odf.read_bytes()
    fake = _FontFakeIo(monkeypatch, INSTALLED, odf)
    mapping = {"FancyMissing": "Liberation Sans", "Noto Sans CJK": "Selawik"}
    report = asyncio.run(
        convert_file_inner(_entry(), True, object(), substitute_missing_fonts=mapping)
    )
    assert report["action"] == "converted", report
    assert report["substitutions"] == [
        {"requested": "FancyMissing", "replacement": "Liberation Sans"},
        {"requested": "Noto Sans CJK", "replacement": "Selawik"},
    ]
    assert "/Docs/doc.pdf" in fake.uploads
    assert odf.read_bytes() == original_bytes


def test_convert_all_fonts_installed_has_empty_substitutions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    odf = _make_odf(tmp_path)
    installed = INSTALLED | {"FancyMissing", "Noto Sans CJK"}
    fake = _FontFakeIo(monkeypatch, installed, odf)
    report = asyncio.run(convert_file_inner(_entry(), True, object()))
    assert report["action"] == "converted", report
    assert report["substitutions"] == []
    assert "/Docs/doc.pdf" in fake.uploads


def test_convert_rejects_invalid_map_before_conversion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    odf = _make_odf(tmp_path)
    fake = _FontFakeIo(monkeypatch, INSTALLED, odf)
    report = asyncio.run(
        convert_file_inner(
            _entry(),
            True,
            object(),
            substitute_missing_fonts={"FancyMissing": "NotInstalled"},
        )
    )
    assert report["action"] == "error"
    assert "invalid substitute_missing_fonts" in report["error"]
    assert fake.uploads == {}
