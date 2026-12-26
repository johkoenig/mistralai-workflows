# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Content tests for the pdf-* workflows: real CC0 fixtures, real PDF processing.

Unlike the step tests (faked activities and subprocesses), these tests run the
actual document processing - split, merge/interleave, text extraction and the
OCR-quality heuristic - against the CC0-licensed PDF fixtures in ./fixtures.
The final test runs a real `ocrmypdf` pass when the binary is installed (CI
installs ghostscript/tesseract/ocrmypdf); it skips on plain runners. No network,
no personal data (the fixtures are lorem-ipsum/CC0 placeholder documents).
"""

import asyncio
import shutil
from pathlib import Path

import pytest
from pypdf import PdfReader
from worker.workflows.util import ocr, pdf_ops

pytestmark = pytest.mark.integration


FIXTURES = Path(__file__).parent / "fixtures"
LOREM_2P = FIXTURES / "lorem-ipsum-2pages.pdf"
CC0_TEXT = FIXTURES / "cc0-text-only.pdf"
IMAGE_ONLY = FIXTURES / "image-only-page.pdf"

HAS_OCR_STACK = (
    shutil.which("ocrmypdf") is not None and shutil.which("tesseract") is not None
)


def _page_texts(path: Path) -> list[str]:
    return [(page.extract_text() or "") for page in PdfReader(str(path)).pages]


def test_split_fixture_parts_keep_original_pages(tmp_path: Path) -> None:
    """pdf-split core: splitting the real 2-page fixture yields one part per page, content intact."""
    out1 = tmp_path / "part-1.pdf"
    out2 = tmp_path / "part-2.pdf"
    pdf_ops.split_pdf_into_ranges(
        str(LOREM_2P), [(1, 1), (2, 2)], [str(out1), str(out2)]
    )
    src_texts = _page_texts(LOREM_2P)
    part1_texts = _page_texts(out1)
    part2_texts = _page_texts(out2)
    assert len(part1_texts) == len(part2_texts) == 1
    assert part1_texts[0].strip() == src_texts[0].strip()
    assert part2_texts[0].strip() == src_texts[1].strip()
    assert "Lorem ipsum" in "".join(src_texts)


def test_concat_fixture_preserves_order_and_content(tmp_path: Path) -> None:
    """pdf-merge core: concatenating real fixtures keeps the input order and per-page content."""
    out = tmp_path / "merged.pdf"
    total, ranges = pdf_ops.concat_pdf_files([str(CC0_TEXT), str(LOREM_2P)], str(out))
    assert total == 3
    assert ranges == [(1, 1), (2, 3)]
    texts = _page_texts(out)
    assert "Public Domain" in texts[0]
    assert texts[1].strip() == _page_texts(LOREM_2P)[0].strip()
    assert texts[2].strip() == _page_texts(LOREM_2P)[1].strip()


def test_front_back_interleave_fixture_content(tmp_path: Path) -> None:
    """pdf-duplex-merge core: duplex interleave of the 2-page fixture yields 4 pages, front first."""
    out = tmp_path / "interleaved.pdf"
    total = pdf_ops.merge_pdf_files(str(LOREM_2P), str(LOREM_2P), str(out))
    assert total == 4
    texts = _page_texts(out)
    src_texts = _page_texts(LOREM_2P)
    # front page 1 first, then the last back page, then front page 2, then back page 1
    assert texts[0].strip() == src_texts[0].strip()
    assert texts[1].strip() == src_texts[1].strip()
    assert texts[2].strip() == src_texts[1].strip()
    assert texts[3].strip() == src_texts[0].strip()


def test_text_fixture_is_detected_and_scores_high_ocr_quality() -> None:
    """pdf-ocr quality gate: a real text-layer fixture is detected and scores high confidence."""
    pages, page_count = pdf_ops.extract_texts(str(CC0_TEXT))
    assert page_count == 1
    assert "Public Domain" in pages[0]
    info = ocr.read_text_info(str(CC0_TEXT))
    assert info["has_text"] is True
    metrics = pdf_ops.ocr_quality_metrics(pages)
    assert metrics["low_confidence"] is False
    assert metrics["metrics"]["empty_pages"] == 0
    assert metrics["metrics"]["alnum_ratio"] > 0.5


def test_image_only_fixture_has_no_text_and_scores_low() -> None:
    """pdf-ocr quality gate: a scan without text layer is detected as such and scores low."""
    info = ocr.read_text_info(str(IMAGE_ONLY))
    assert info["page_count"] == 1
    assert info["has_text"] is False
    metrics = pdf_ops.ocr_quality_metrics(info["pages"])
    assert metrics["low_confidence"] is True
    assert metrics["metrics"]["empty_pages"] == 1


def _render_page_to_image_only_pdf(
    src_pdf: Path, page_index: int, out_pdf: Path, tmp_path: Path
) -> None:
    """Renders one page of the CC0 fixture to an image and wraps it as an image-only PDF.

    The scan input for the OCR test is derived from the vendored CC0 fixture, so no
    additional licensed data is needed; pypdfium2 (worker dep) renders, fpdf2 wraps.
    """
    import pypdfium2 as pdfium
    from fpdf import FPDF

    doc = pdfium.PdfDocument(str(src_pdf))
    png_path = tmp_path / "page.png"
    doc[page_index].render(scale=2.0).to_pil().convert("RGB").save(png_path)
    pdf = FPDF()
    pdf.add_page()
    pdf.image(str(png_path), x=0, y=0, w=210)
    pdf.output(str(out_pdf))


@pytest.mark.skipif(
    not HAS_OCR_STACK,
    reason="ocrmypdf/tesseract are not installed on this runner (CI installs them via apt)",
)
def test_real_ocr_adds_text_layer_to_scanned_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """pdf-ocr end to end: a real ocrmypdf run turns a scanned page into a searchable PDF."""
    monkeypatch.setattr(ocr, "activity_heartbeat", lambda payload: None)
    scan = tmp_path / "scan.pdf"
    _render_page_to_image_only_pdf(LOREM_2P, 0, scan, tmp_path)
    assert ocr.read_text_info(str(scan))["has_text"] is False  # genuinely no text layer
    out = tmp_path / "ocr.pdf"
    result = asyncio.run(ocr.run_ocrmypdf(str(scan), str(out), force=True))
    assert result["ok"] is True, result
    info = ocr.read_text_info(str(out))
    assert info["has_text"] is True
    assert len(" ".join(info["pages"]).strip()) > 20
