"""Behavior tests for worker.workflows.util.ocr: command building, PDF inspection/rendering,
heartbeat wrapper and the ocrmypdf subprocess runner (faked process, no binary)."""

from __future__ import annotations

import asyncio
import pathlib

import pytest
from worker.workflows.util import ocr

pytestmark = pytest.mark.unit


def _make_pdf(path, pages: int = 1) -> None:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=100)
    with open(path, "wb") as handle:
        writer.write(handle)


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


def _install_fake_exec(monkeypatch, proc=None, exc=None, write_output: bool = False):
    async def fake_exec(*cmd, **kwargs):
        if exc is not None:
            raise exc
        if write_output:
            await asyncio.to_thread(pathlib.Path(cmd[-1]).write_bytes, b"%PDF-fake")
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)


@pytest.fixture(autouse=True)
def _no_real_heartbeats(monkeypatch):
    monkeypatch.setattr(ocr, "activity_heartbeat", lambda payload: None)
    monkeypatch.setattr(ocr, "HEARTBEAT_INTERVAL_S", 0.01)


class TestBuildOcrCommand:
    def test_defaults_include_rotate_deskew_languages(self):
        cmd = ocr.build_ocr_command("in.pdf", "out.pdf")
        assert cmd[:2] == ["ocrmypdf", "-l"]
        assert ocr.OCR_LANGUAGES in cmd
        assert "--rotate-pages" in cmd
        assert "--deskew" in cmd
        assert cmd[-2:] == ["in.pdf", "out.pdf"]

    def test_toggles_off_and_force(self):
        cmd = ocr.build_ocr_command("i", "o", rotate=False, deskew=False, force=True)
        assert "--rotate-pages" not in cmd
        assert "--deskew" not in cmd
        assert cmd[-4:] == ["--mode", "force", "i", "o"]


class TestReadTextInfo:
    def test_blank_pdf_has_no_text(self, tmp_path):
        pdf = tmp_path / "blank.pdf"
        _make_pdf(pdf, pages=2)
        info = ocr.read_text_info(str(pdf))
        assert info == {"pages": ["", ""], "page_count": 2, "has_text": False}


class TestRenderPdfPages:
    def test_renders_requested_pages_and_skips_out_of_range(self, tmp_path):
        pdf = tmp_path / "doc.pdf"
        _make_pdf(pdf, pages=2)
        pngs = ocr.render_pdf_pages(str(pdf), [1, 99])
        assert set(pngs) == {1}
        assert pngs[1].startswith(b"\x89PNG")

    def test_max_px_scaling(self, tmp_path):
        pdf = tmp_path / "doc.pdf"
        _make_pdf(pdf, pages=1)
        pngs = ocr.render_pdf_pages(str(pdf), [1], max_px=50)
        assert pngs[1].startswith(b"\x89PNG")


class TestRunWithHeartbeat:
    async def test_returns_blocking_result_and_beats(self, monkeypatch):
        import time

        beats: list[dict] = []
        monkeypatch.setattr(ocr, "activity_heartbeat", beats.append)

        def blocking(a, b=0):
            deadline = time.monotonic() + 5
            while not beats and time.monotonic() < deadline:
                time.sleep(0.001)
            return a + b

        result = await ocr.run_with_heartbeat(blocking, 2, b=3)
        assert result == 5
        assert len(beats) >= 1


class TestRunOcrmypdf:
    async def test_success(self, monkeypatch, tmp_path):
        out = tmp_path / "out.pdf"
        _install_fake_exec(monkeypatch, proc=_FakeProc(0), write_output=True)
        result = await ocr.run_ocrmypdf("in.pdf", str(out))
        assert result == {"ok": True, "error": None}

    async def test_nonzero_exit_returns_trimmed_stderr(self, monkeypatch, tmp_path):
        _install_fake_exec(
            monkeypatch, proc=_FakeProc(1, stderr=b"boom happened"), write_output=True
        )
        result = await ocr.run_ocrmypdf("in.pdf", str(tmp_path / "out.pdf"))
        assert result["ok"] is False
        assert "exit code 1" in result["error"]
        assert "boom happened" in result["error"]

    async def test_missing_binary(self, monkeypatch, tmp_path):
        _install_fake_exec(monkeypatch, exc=FileNotFoundError())
        result = await ocr.run_ocrmypdf("in.pdf", str(tmp_path / "out.pdf"))
        assert result["ok"] is False
        assert "not installed" in result["error"]

    async def test_timeout_kills_process(self, monkeypatch, tmp_path):
        proc = _FakeProc(0, hang=True)
        _install_fake_exec(monkeypatch, proc=proc)
        result = await ocr.run_ocrmypdf(
            "in.pdf", str(tmp_path / "out.pdf"), timeout_s=0
        )
        assert result["ok"] is False
        assert "timeout" in result["error"]
        assert proc.killed is True

    async def test_missing_output_counts_as_failure(self, monkeypatch, tmp_path):
        _install_fake_exec(monkeypatch, proc=_FakeProc(0), write_output=False)
        result = await ocr.run_ocrmypdf("in.pdf", str(tmp_path / "out.pdf"))
        assert result["ok"] is False
