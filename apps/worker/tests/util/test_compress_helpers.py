# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for worker/compress.py: gs command building, savings decision, metadata flags."""

import asyncio
import pathlib
import shutil
from pathlib import Path
from typing import Any

import pytest
from worker.workflows.util.compress import (
    COMPRESS_PROFILES,
    MIN_DPI_FLOOR,
    build_gs_command,
    looks_like_pdf,
    read_vision_flag,
    reapply_vision_flag,
    should_replace,
    write_vision_flag,
)

pytestmark = pytest.mark.unit

HAS_GS = shutil.which("gs") is not None
needs_gs = pytest.mark.skipif(not HAS_GS, reason="ghostscript not installed locally")


def _make_pdf(path: Path, pages: int = 1) -> None:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    with open(path, "wb") as handle:
        writer.write(handle)


def test_every_profile_enforces_the_300dpi_floor() -> None:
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


def test_profiles_differ_above_the_floor() -> None:
    archive = build_gs_command("archive", "in.pdf", "out.pdf")
    web = build_gs_command("web", "in.pdf", "out.pdf")
    assert archive != web
    assert "-dJPEGQ=85" in archive
    assert "-dJPEGQ=60" in web
    assert "-sColorConversionStrategy=LeaveColorUnchanged" in archive
    assert "-sColorConversionStrategy=RGB" in web


def test_pdfa_is_a_separate_flag_not_a_profile() -> None:
    cmd = build_gs_command("archive", "in.pdf", "out.pdf", pdfa=True)
    assert "-dPDFA=3" in cmd
    assert "-dPDFACompatibilityPolicy=1" in cmd
    # pdfa overrides the color conversion strategy (PDF/A needs RGB)
    assert "-sColorConversionStrategy=RGB" in cmd


def test_unknown_profile_raises() -> None:
    with pytest.raises(KeyError):
        build_gs_command("nope", "in.pdf", "out.pdf")


def test_should_replace_threshold() -> None:
    assert should_replace(1000, 700, 0.2) is True
    assert should_replace(1000, 800, 0.2) is True  # exactly 20% smaller
    assert should_replace(1000, 900, 0.2) is False
    assert should_replace(1000, 1200, 0.2) is False  # larger -> never replace
    assert should_replace(0, 10, 0.2) is True


def test_vision_flag_roundtrip(tmp_path: Path) -> None:
    src = tmp_path / "src.pdf"
    _make_pdf(src, 2)
    assert read_vision_flag(str(src)) is None
    flag = {"model": "mistral-small-latest", "confidence": 0.9}
    out = tmp_path / "out.pdf"
    write_vision_flag(str(src), str(out), flag)
    assert read_vision_flag(str(out)) == flag


def test_reapply_vision_flag_only_when_present(tmp_path: Path) -> None:
    src = tmp_path / "src.pdf"
    _make_pdf(src)
    compressed = tmp_path / "compressed.pdf"
    _make_pdf(compressed)
    out = tmp_path / "out.pdf"
    # no flag in source -> nothing re-applied, no output file
    assert reapply_vision_flag(str(src), str(compressed), str(out)) is False
    assert not out.exists()
    # flag in source -> re-applied to the compressed copy
    src_flagged = tmp_path / "src_flagged.pdf"
    write_vision_flag(str(src), str(src_flagged), {"model": "m", "confidence": 0.7})
    assert reapply_vision_flag(str(src_flagged), str(compressed), str(out)) is True
    assert read_vision_flag(str(out)) == {"model": "m", "confidence": 0.7}


def _make_text_pdf(path: Path) -> None:
    """One page with a real text layer (base-14 Helvetica + Tj)."""
    from pikepdf import Dictionary, Name, Pdf

    pdf = Pdf.new()
    page = pdf.add_blank_page(page_size=(200, 200))
    font = pdf.make_indirect(
        Dictionary(
            Type=Name("/Font"), Subtype=Name("/Type1"), BaseFont=Name("/Helvetica")
        )
    )
    page.Resources = Dictionary(Font=Dictionary(F1=font))
    page.Contents = pdf.make_stream(b"BT /F1 12 Tf 20 100 Td (Hallo Welt) Tj ET")
    pdf.save(path)


def _make_image_pdf(path: Path, img_px: int, page_pt: float = 288.0) -> None:
    """One page (page_pt x page_pt points = 4x4 inch) with a square RGB image."""
    import zlib

    from pikepdf import Dictionary, Name, Pdf

    pdf = Pdf.new()
    raw = zlib.compress(bytes((200, 30, 30)) * (img_px * img_px))
    xobj = pdf.make_stream(raw)
    xobj.Type = Name("/XObject")
    xobj.Subtype = Name("/Image")
    xobj.Width = img_px
    xobj.Height = img_px
    xobj.ColorSpace = Name("/DeviceRGB")
    xobj.BitsPerComponent = 8
    xobj.Filter = Name("/FlateDecode")
    page = pdf.add_blank_page(page_size=(page_pt, page_pt))
    page.Resources = Dictionary(XObject=Dictionary(Im0=xobj))
    page.Contents = pdf.make_stream(
        f"q {page_pt} 0 0 {page_pt} 0 0 cm /Im0 Do Q".encode()
    )
    pdf.save(path)


def _first_image_px(pdf_path: Path) -> int:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    img = reader.pages[0].images[0].image
    assert img is not None
    return img.width


def _has_text_objects(pdf_path: Path) -> bool:
    """Structural text-layer check: a font resource plus Tj/TJ operators."""
    import pikepdf

    with pikepdf.open(pdf_path) as pdf:
        page = pdf.pages[0]
        resources: Any = page.get("/Resources", {})
        if "/Font" not in resources:
            return False
        contents = page.Contents.read_bytes()
        return b"Tj" in contents or b"TJ" in contents


@needs_gs
def test_gs_keeps_text_layer_and_vision_flag(tmp_path: Path) -> None:
    # text layer + /VisionOcrPass flag must survive compression
    import asyncio

    from worker.workflows.util.compress import run_gs
    from worker.workflows.util.ocr import read_text_info

    src = tmp_path / "text.pdf"
    _make_text_pdf(src)
    assert read_text_info(str(src))["has_text"] is True  # sanity: source has text
    flagged = tmp_path / "flagged_src.pdf"
    write_vision_flag(str(src), str(flagged), {"model": "m", "confidence": 0.8})

    out = tmp_path / "out.pdf"
    run = asyncio.run(
        run_gs(build_gs_command("archive", str(flagged), str(out)), str(out))
    )
    assert run["ok"], run["error"]
    # text layer survives (structurally: font + text operators still present)
    assert _has_text_objects(out)
    # vision flag survives (re-applied after gs, which may drop /Info)
    out_flagged = tmp_path / "out_flagged.pdf"
    assert reapply_vision_flag(str(flagged), str(out), str(out_flagged))
    assert read_vision_flag(str(out_flagged)) == {"model": "m", "confidence": 0.8}


@needs_gs
def test_gs_never_downsamples_below_300dpi(tmp_path: Path) -> None:
    # 2400 px on a 4 inch page = 600 dpi source; after compression the image
    # must still be >= 300 dpi (>= 1200 px on 4 inches)
    import asyncio

    from worker.workflows.util.compress import run_gs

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
def test_failed_gs_run_leaves_original_untouched(tmp_path: Path) -> None:
    # a gs failure (here: the output path is not writable, with pdfa=true to
    # exercise that branch too) must produce no output file and leave the
    # original byte-identical - the caller only replaces the file after a
    # successful run
    import asyncio

    from worker.workflows.util.compress import run_gs

    src = tmp_path / "src.pdf"
    _make_text_pdf(src)
    before = src.read_bytes()

    out = tmp_path / "no-such-dir" / "out.pdf"
    run = asyncio.run(
        run_gs(build_gs_command("archive", str(src), str(out), pdfa=True), str(out))
    )
    assert run["ok"] is False
    assert src.read_bytes() == before
    assert not out.exists()


class _FakeStream:
    def __init__(self, data: bytes):
        self._data = data

    async def read(self) -> bytes:
        return self._data


class _FakeProc:
    def __init__(
        self,
        returncode: int = 0,
        stdout: bytes = b"",
        stderr: bytes = b"",
        hang: bool = False,
    ):
        self.returncode = returncode
        self.stdout = _FakeStream(stdout)
        self.stderr = _FakeStream(stderr)
        self.killed = False
        self._hang = hang

    async def wait(self) -> int:
        while self._hang and not self.killed:
            await asyncio.sleep(0.01)
        return self.returncode

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


class TestRunGsWithFakedProcess:
    """run_gs subprocess handling without a real ghostscript binary."""

    def _install(
        self,
        monkeypatch: pytest.MonkeyPatch,
        proc: _FakeProc | None = None,
        exc: Exception | None = None,
        write_output: bool = False,
    ) -> None:
        from worker.workflows.util import compress

        monkeypatch.setattr(compress, "activity_heartbeat", lambda payload: None)
        monkeypatch.setattr(compress, "HEARTBEAT_INTERVAL_S", 0.01)

        async def fake_exec(*cmd: str, **kwargs: Any) -> _FakeProc | None:
            if exc is not None:
                raise exc
            if write_output:
                await asyncio.to_thread(pathlib.Path(cmd[-1]).write_bytes, b"%PDF-fake")
            return proc

        monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    def test_success(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        from worker.workflows.util.compress import run_gs

        out = tmp_path / "out.pdf"
        self._install(monkeypatch, proc=_FakeProc(0), write_output=True)
        run = asyncio.run(run_gs(["gs", "-o", str(out)], str(out)))
        assert run == {"ok": True, "error": None}

    def test_nonzero_exit_reports_output(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        from worker.workflows.util.compress import run_gs

        out = tmp_path / "out.pdf"
        self._install(
            monkeypatch, proc=_FakeProc(2, stderr=b"gs broke"), write_output=True
        )
        run = asyncio.run(run_gs(["gs", "-o", str(out)], str(out)))
        assert run["ok"] is False
        assert "gs broke" in run["error"]

    def test_missing_binary(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        from worker.workflows.util.compress import run_gs

        self._install(monkeypatch, exc=FileNotFoundError())
        run = asyncio.run(run_gs(["gs"], str(tmp_path / "out.pdf")))
        assert run["ok"] is False
        assert "not installed" in run["error"]

    def test_timeout_kills_process(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        from worker.workflows.util.compress import run_gs

        proc = _FakeProc(0, hang=True)
        self._install(monkeypatch, proc=proc)
        run = asyncio.run(run_gs(["gs"], str(tmp_path / "out.pdf"), timeout_s=0))
        assert run["ok"] is False
        assert "timeout" in run["error"]
        assert proc.killed is True


def test_pdfa_never_disables_gs_safer() -> None:
    # security (#86): the gs sandbox must stay on for the untrusted input file;
    # -dNOSAFER would re-enable PostScript %pipe% and unrestricted file access
    for pdfa in (False, True):
        cmd = build_gs_command("archive", "in.pdf", "out.pdf", pdfa=pdfa)
        assert "-dNOSAFER" not in cmd
    cmd = build_gs_command("archive", "in.pdf", "out.pdf", pdfa=True)
    assert "-dSAFER" in cmd
    permits = [flag for flag in cmd if flag.startswith("--permit-file-read=")]
    assert permits, "pdfa needs the bundled ICC profiles readable under SAFER"
    assert all("ICCProfiles" in flag for flag in permits)


def test_looks_like_pdf(tmp_path: Path) -> None:
    # gs sniffs content by magic, not extension: a PostScript file named *.pdf
    # must be rejected before it reaches the interpreter
    pdf = tmp_path / "scan.pdf"
    _make_pdf(pdf)
    assert looks_like_pdf(str(pdf))

    ps = tmp_path / "evil.pdf"
    ps.write_bytes(b"%!PS-Adobe-3.0\n(%pipe%id) (w) file\n")
    assert not looks_like_pdf(str(ps))

    junk = tmp_path / "junk.pdf"
    junk.write_bytes(b"\x00\x01garbage without any magic")
    assert not looks_like_pdf(str(junk))

    # the PDF spec allows the header within the first 1024 bytes
    prefixed = tmp_path / "prefixed.pdf"
    prefixed.write_bytes(b"%" + b" " * 100 + b"%PDF-1.4\n%%EOF\n")
    assert looks_like_pdf(str(prefixed))
