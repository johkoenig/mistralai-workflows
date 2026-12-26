# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the untrusted-input bounds of the PDF pipeline (issue #87).

Download byte cap (http_get), page/text caps (extract_texts) and the parse
deadline (bounded wrappers) must turn a crafted oversized PDF into a clean
error instead of stalling or OOM-killing the worker.
"""

import asyncio
import os
import time
from pathlib import Path

import pytest
from worker.workflows.util import ocr, pdf_ops
from worker.workflows.util.ocr import read_text_info_bounded
from worker.workflows.util.pdf_ops import extract_texts, extract_texts_bounded, http_get

pytestmark = pytest.mark.unit


def _make_pdf(path: Path, pages: int = 1, text: str = "Hello") -> None:
    """Writes a small real PDF with `pages` pages, each carrying `text`."""
    from fpdf import FPDF

    pdf = FPDF()
    for _ in range(pages):
        pdf.add_page()
        pdf.set_font("helvetica", size=12)
        pdf.cell(text=text)
    pdf.output(str(path))


def test_http_get_streams_small_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # file:// stands in for the connector URL here; the https/host allowlist itself
    # is covered in test_connector_urls.py
    monkeypatch.setattr(pdf_ops, "check_connector_url", lambda url: None)
    src = tmp_path / "src.bin"
    src.write_bytes(b"x" * 4096)
    dest = tmp_path / "dest.bin"
    http_get(f"file://{src}", str(dest))
    assert dest.read_bytes() == b"x" * 4096


def test_http_get_caps_download_bytes_and_cleans_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdf_ops, "check_connector_url", lambda url: None)
    src = tmp_path / "big.bin"
    src.write_bytes(os.urandom(3 * 1024 * 1024))
    dest = tmp_path / "dest.bin"
    monkeypatch.setattr(pdf_ops, "MAX_DOWNLOAD_BYTES", 1024 * 1024)
    with pytest.raises(ValueError, match="MAX_DOWNLOAD_BYTES"):
        http_get(f"file://{src}", str(dest))
    assert not dest.exists()


def test_extract_texts_caps_page_count(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = tmp_path / "many.pdf"
    _make_pdf(pdf, pages=3)
    monkeypatch.setattr(pdf_ops, "MAX_PAGES", 2)
    with pytest.raises(ValueError, match="MAX_PAGES"):
        extract_texts(str(pdf))


def test_extract_texts_caps_total_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = tmp_path / "bigtext.pdf"
    _make_pdf(pdf, pages=2, text="A" * 1000)
    monkeypatch.setattr(pdf_ops, "MAX_TOTAL_TEXT_CHARS", 100)
    with pytest.raises(ValueError, match="MAX_TOTAL_TEXT_CHARS"):
        extract_texts(str(pdf))


def test_extract_texts_accepts_normal_pdf(tmp_path: Path) -> None:
    pdf = tmp_path / "ok.pdf"
    _make_pdf(pdf, pages=2, text="scan")
    pages, count = extract_texts(str(pdf))
    assert count == 2
    assert any("scan" in page for page in pages)


async def test_extract_texts_bounded_returns_result(tmp_path: Path) -> None:
    pdf = tmp_path / "ok.pdf"
    _make_pdf(pdf)
    pages, count = await extract_texts_bounded(str(pdf))
    assert count == 1
    assert isinstance(pages, list)


async def test_extract_texts_bounded_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(_path: str) -> tuple[list[str], int]:
        time.sleep(5)
        return [], 0

    monkeypatch.setattr(pdf_ops, "extract_texts", slow)
    monkeypatch.setattr(pdf_ops, "PDF_PARSE_TIMEOUT_S", 1)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(
            asyncio.to_thread(pdf_ops.extract_texts, "x"), timeout=0.05
        )
    # the bounded wrapper enforces the same deadline
    with pytest.raises(TimeoutError):
        await extract_texts_bounded("x")


async def test_read_text_info_bounded_ok_and_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = tmp_path / "ok.pdf"
    _make_pdf(pdf)
    info = await read_text_info_bounded(str(pdf))
    assert info["page_count"] == 1

    def slow(_path: str) -> dict[str, object]:
        time.sleep(5)
        return {}

    monkeypatch.setattr(ocr, "read_text_info", slow)
    monkeypatch.setattr(ocr, "PDF_PARSE_TIMEOUT_S", 0.05)
    with pytest.raises(TimeoutError):
        await read_text_info_bounded(str(pdf))
