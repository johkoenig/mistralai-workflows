# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Behavior tests for worker.workflows.util.ocr: command building, PDF inspection/rendering,
heartbeat wrapper and the ocrmypdf subprocess runner (faked process, no binary)."""

from __future__ import annotations

import asyncio
import pathlib
from pathlib import Path
from typing import Any

import pytest
from worker.workflows.util import ocr

pytestmark = pytest.mark.unit


def _make_pdf(path: Path, pages: int = 1, width: float = 200, height: float = 100) -> None:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=width, height=height)
    with open(path, "wb") as handle:
        writer.write(handle)


def _jpeg_size(data: bytes) -> tuple[int, int]:
    import io

    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        return image.size


class _FakeStream:
    def __init__(self, data: bytes):
        self._data = data

    async def read(self) -> bytes:
        return self._data


class _FakeProc:
    def __init__(self, returncode: int = 0, stderr: bytes = b"", hang: bool = False):
        self.returncode = returncode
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


def _install_fake_exec(
    monkeypatch: pytest.MonkeyPatch,
    proc: _FakeProc | None = None,
    exc: Exception | None = None,
    write_output: bool = False,
) -> None:
    async def fake_exec(*cmd: str, **kwargs: Any) -> _FakeProc | None:
        if exc is not None:
            raise exc
        if write_output:
            await asyncio.to_thread(pathlib.Path(cmd[-1]).write_bytes, b"%PDF-fake")
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)


@pytest.fixture(autouse=True)
def _no_real_heartbeats(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr, "activity_heartbeat", lambda payload: None)
    monkeypatch.setattr(ocr, "HEARTBEAT_INTERVAL_S", 0.01)


class TestBuildOcrCommand:
    def test_defaults_include_rotate_deskew_languages(self) -> None:
        cmd = ocr.build_ocr_command("in.pdf", "out.pdf")
        assert cmd[:2] == ["ocrmypdf", "-l"]
        assert ocr.OCR_LANGUAGES in cmd
        assert "--rotate-pages" in cmd
        assert "--deskew" in cmd
        assert cmd[-2:] == ["in.pdf", "out.pdf"]

    def test_toggles_off_and_force(self) -> None:
        cmd = ocr.build_ocr_command("i", "o", rotate=False, deskew=False, force=True)
        assert "--rotate-pages" not in cmd
        assert "--deskew" not in cmd
        assert cmd[-4:] == ["--mode", "force", "i", "o"]


class TestReadTextInfo:
    def test_blank_pdf_has_no_text(self, tmp_path: Path) -> None:
        pdf = tmp_path / "blank.pdf"
        _make_pdf(pdf, pages=2)
        info = ocr.read_text_info(str(pdf))
        assert info == {"pages": ["", ""], "page_count": 2, "has_text": False}


class TestRenderPdfPages:
    def test_renders_requested_pages_and_skips_out_of_range(self, tmp_path: Path) -> None:
        pdf = tmp_path / "doc.pdf"
        _make_pdf(pdf, pages=2)
        renders = ocr.render_pdf_pages(str(pdf), [1, 99])
        assert set(renders) == {1}
        assert renders[1].startswith(b"\xff\xd8")  # JPEG SOI marker

    def test_jpeg_encoding(self, tmp_path: Path) -> None:
        import io

        from PIL import Image

        pdf = tmp_path / "doc.pdf"
        _make_pdf(pdf, pages=1)
        renders = ocr.render_pdf_pages(str(pdf), [1])
        with Image.open(io.BytesIO(renders[1])) as image:
            assert image.format == "JPEG"
            assert image.mode == "RGB"

    def test_a4_renders_at_300_dpi_by_default(self, tmp_path: Path) -> None:
        # A4 = 595 x 842 pt; at 300 dpi (scale = 300/72) -> 2480 x 3508 px
        pdf = tmp_path / "a4.pdf"
        _make_pdf(pdf, pages=1, width=595, height=842)
        renders = ocr.render_pdf_pages(str(pdf), [1])
        width, height = _jpeg_size(renders[1])
        assert 2479 <= width <= 2481
        assert 3508 <= height <= 3510

    def test_max_px_caps_oversized_pages(self, tmp_path: Path) -> None:
        pdf = tmp_path / "a4.pdf"
        _make_pdf(pdf, pages=1, width=595, height=842)
        renders = ocr.render_pdf_pages(str(pdf), [1], max_px=1000)
        width, height = _jpeg_size(renders[1])
        assert max(width, height) <= 1000
        assert 999 <= max(width, height) <= 1000  # capped at the longest edge

    def test_max_px_scaling(self, tmp_path: Path) -> None:
        pdf = tmp_path / "doc.pdf"
        _make_pdf(pdf, pages=1)
        renders = ocr.render_pdf_pages(str(pdf), [1], max_px=50)
        assert renders[1].startswith(b"\xff\xd8")
        width, height = _jpeg_size(renders[1])
        assert max(width, height) <= 50


class TestRunWithHeartbeat:
    async def test_returns_blocking_result_and_beats(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import time

        beats: list[dict[str, Any]] = []
        monkeypatch.setattr(ocr, "activity_heartbeat", beats.append)

        def blocking(a: int, b: int = 0) -> int:
            deadline = time.monotonic() + 5
            while not beats and time.monotonic() < deadline:
                time.sleep(0.001)
            return a + b

        result = await ocr.run_with_heartbeat(blocking, 2, b=3)
        assert result == 5
        assert len(beats) >= 1


class TestRunOcrmypdf:
    async def test_success(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        out = tmp_path / "out.pdf"
        _install_fake_exec(monkeypatch, proc=_FakeProc(0), write_output=True)
        result = await ocr.run_ocrmypdf("in.pdf", str(out))
        assert result == {"ok": True, "error": None}

    async def test_nonzero_exit_returns_trimmed_stderr(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        _install_fake_exec(
            monkeypatch, proc=_FakeProc(1, stderr=b"boom happened"), write_output=True
        )
        result = await ocr.run_ocrmypdf("in.pdf", str(tmp_path / "out.pdf"))
        assert result["ok"] is False
        assert "exit code 1" in result["error"]
        assert "boom happened" in result["error"]

    async def test_missing_binary(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        _install_fake_exec(monkeypatch, exc=FileNotFoundError())
        result = await ocr.run_ocrmypdf("in.pdf", str(tmp_path / "out.pdf"))
        assert result["ok"] is False
        assert "not installed" in result["error"]

    async def test_timeout_kills_process(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        proc = _FakeProc(0, hang=True)
        _install_fake_exec(monkeypatch, proc=proc)
        result = await ocr.run_ocrmypdf(
            "in.pdf", str(tmp_path / "out.pdf"), timeout_s=0
        )
        assert result["ok"] is False
        assert "timeout" in result["error"]
        assert proc.killed is True

    async def test_missing_output_counts_as_failure(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        _install_fake_exec(monkeypatch, proc=_FakeProc(0), write_output=False)
        result = await ocr.run_ocrmypdf("in.pdf", str(tmp_path / "out.pdf"))
        assert result["ok"] is False
