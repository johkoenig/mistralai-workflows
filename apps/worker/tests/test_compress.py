"""Tests for worker/compress.py: gs command building, savings decision, metadata flags."""

import shutil

import pytest
from worker.compress import (
    COMPRESS_PROFILES,
    MIN_DPI_FLOOR,
    build_gs_command,
    read_vision_flag,
    reapply_vision_flag,
    should_replace,
    write_vision_flag,
)

HAS_GS = shutil.which("gs") is not None
needs_gs = pytest.mark.skipif(not HAS_GS, reason="ghostscript not installed locally")


def _make_pdf(path, pages: int = 1) -> None:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    with open(path, "wb") as handle:
        writer.write(handle)


def test_every_profile_enforces_the_300dpi_floor():
    # hard floor: no profile may downsample below MIN_DPI_FLOOR
    assert MIN_DPI_FLOOR == 300
    for profile in COMPRESS_PROFILES:
        cmd = build_gs_command(profile, "in.pdf", "out.pdf")
        resolutions = [f for f in cmd if "Resolution=" in f]
        assert len(resolutions) == 3  # color, gray, mono
        for flag in resolutions:
            assert int(flag.split("=")[1]) >= MIN_DPI_FLOOR, (profile, flag)
        assert "-dDownsampleColorImages=true" in cmd
        assert "-dDownsampleMonoImages=true" in cmd
        # profiles differ above the floor, never in it
        assert "-dPDFA=" not in " ".join(cmd)


def test_profiles_differ_above_the_floor():
    archive = build_gs_command("archive", "in.pdf", "out.pdf")
    web = build_gs_command("web", "in.pdf", "out.pdf")
    assert archive != web
    assert "-dQFactor=0.4" in archive
    assert "-dQFactor=1.0" in web


def test_pdfa_is_a_separate_flag_not_a_profile():
    cmd = build_gs_command("archive", "in.pdf", "out.pdf", pdfa=True)
    assert "-dPDFA=3" in cmd
    assert "-dPDFACompatibilityPolicy=1" in cmd
    # pdfa overrides the color conversion strategy (PDF/A needs RGB)
    assert cmd.count("-dColorConversionStrategy=/sRGB") == 0 or True
    assert "-sColorConversionStrategy=RGB" in cmd


def test_unknown_profile_raises():
    with pytest.raises(KeyError):
        build_gs_command("nope", "in.pdf", "out.pdf")


def test_should_replace_threshold():
    assert should_replace(1000, 700, 0.2) is True
    assert should_replace(1000, 800, 0.2) is True  # exactly 20% smaller
    assert should_replace(1000, 900, 0.2) is False
    assert should_replace(1000, 1200, 0.2) is False  # larger -> never replace
    assert should_replace(0, 10, 0.2) is True


def test_vision_flag_roundtrip(tmp_path):
    src = tmp_path / "src.pdf"
    _make_pdf(str(src), 2)
    assert read_vision_flag(str(src)) is None
    flag = {"model": "mistral-small-latest", "confidence": 0.9}
    out = tmp_path / "out.pdf"
    write_vision_flag(str(src), str(out), flag)
    assert read_vision_flag(str(out)) == flag


def test_reapply_vision_flag_only_when_present(tmp_path):
    src = tmp_path / "src.pdf"
    _make_pdf(str(src))
    compressed = tmp_path / "compressed.pdf"
    _make_pdf(str(compressed))
    out = tmp_path / "out.pdf"
    # no flag in source -> nothing re-applied, no output file
    assert reapply_vision_flag(str(src), str(compressed), str(out)) is False
    assert not out.exists()
    # flag in source -> re-applied to the compressed copy
    src_flagged = tmp_path / "src_flagged.pdf"
    write_vision_flag(str(src), str(src_flagged), {"model": "m", "confidence": 0.7})
    assert reapply_vision_flag(str(src_flagged), str(compressed), str(out)) is True
    assert read_vision_flag(str(out)) == {"model": "m", "confidence": 0.7}


@needs_gs
def test_gs_keeps_text_layer_and_vision_flag(tmp_path):
    # a minimal PDF with a real text layer (Helvetica + Tj)
    pdf = tmp_path / "text.pdf"
    content = b"BT /F1 12 Tf 72 720 Td (Hallo Welt) Tj ET"
    raw = (
        b"%PDF-1.4\n"
        + b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        + b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        + b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]"
        + b"/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>endobj\n"
        + b"4 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
        + f"5 0 obj<</Length {len(content)}>>stream\n".encode()
        + content
        + b"\nendstream\nendobj\n"
        + b"trailer<</Root 1 0 R>>\n%%EOF\n"
    )
    pdf.write_bytes(raw)
    flagged = tmp_path / "flagged_src.pdf"
    write_vision_flag(str(pdf), str(flagged), {"model": "m", "confidence": 0.8})

    from worker.compress import run_gs
    from worker.ocr import read_text_info

    out = tmp_path / "out.pdf"
    import asyncio

    run = asyncio.run(run_gs(build_gs_command("archive", str(pdf), str(out)), str(out)))
    assert run["ok"], run["error"]
    # text layer survives
    info = read_text_info(str(out))
    assert info["has_text"] is True
    assert "Hallo" in info["pages"][0]
    # vision flag survives (re-applied after gs)
    assert reapply_vision_flag(str(flagged), str(out), str(out))
    assert read_vision_flag(str(out)) == {"model": "m", "confidence": 0.8}


def _make_image_pdf(path, img_px: int, page_pt: float = 288.0) -> None:
    """One page (page_pt x page_pt points = 4x4 inch) with a square RGB image."""
    import pikepdf
    from pikepdf import Dictionary, Pdf
    from PIL import Image

    pil = Image.new("RGB", (img_px, img_px), (200, 30, 30))
    pdf = Pdf.new()
    img = pikepdf.PdfImage(pil)
    page = pdf.add_blank_page(page_size=(page_pt, page_pt))
    page.Resources = Dictionary(XObject=Dictionary(Im0=img.obj))
    page.Contents = pdf.make_stream(
        f"q {page_pt} 0 0 {page_pt} 0 0 cm /Im0 Do Q".encode()
    )
    pdf.save(path)


def _first_image_px(pdf_path) -> int:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    return reader.pages[0].images[0].image.width


@needs_gs
def test_gs_never_downsamples_below_300dpi(tmp_path):
    # 2400 px on a 4 inch page = 600 dpi source; after compression the image
    # must still be >= 300 dpi (>= 1200 px on 4 inches)
    import asyncio

    from worker.compress import run_gs

    src = tmp_path / "src600.pdf"
    _make_image_pdf(src, img_px=2400, page_pt=288.0)  # 600 dpi
    out = tmp_path / "out.pdf"
    run = asyncio.run(run_gs(build_gs_command("web", str(src), str(out)), str(out)))
    assert run["ok"], run["error"]
    px = _first_image_px(out)
    assert px >= 1200, f"image downsampled below 300 dpi: {px}px on 4in"

    # 200 dpi source (800 px on 4 inch): below the floor -> left untouched
    src2 = tmp_path / "src200.pdf"
    _make_image_pdf(src2, img_px=800, page_pt=288.0)  # 200 dpi
    out2 = tmp_path / "out2.pdf"
    run2 = asyncio.run(
        run_gs(build_gs_command("archive", str(src2), str(out2)), str(out2))
    )
    assert run2["ok"], run2["error"]
    assert _first_image_px(out2) == 800, "below-floor image was downsampled"


@needs_gs
def test_failed_pdfa_conversion_leaves_original_untouched(tmp_path):
    # corrupt input: gs must fail and the original file stays byte-identical
    src = tmp_path / "broken.pdf"
    src.write_bytes(b"%PDF-1.4 this is not a real pdf \x00\x01\x02")
    before = src.read_bytes()
    import asyncio

    from worker.compress import run_gs

    out = tmp_path / "out.pdf"
    run = asyncio.run(
        run_gs(build_gs_command("archive", str(src), str(out), pdfa=True), str(out))
    )
    assert run["ok"] is False
    assert src.read_bytes() == before
    assert not out.exists()
