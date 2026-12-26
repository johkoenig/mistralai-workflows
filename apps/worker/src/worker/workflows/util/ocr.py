# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Reusable PDF OCR processing (OCRmyPDF/Tesseract).

Encapsulates the OCR pipeline as a single ocrmypdf call with individually
switchable preprocessing steps: automatic page rotation (--rotate-pages),
deskew (--deskew) and text recognition (-l deu+eng). Rotate and deskew run
as preprocessing within the same rasterization pass; separate calls would
cause quality loss through recompression and multiplied runtime.

Memory lock: ocrmypdf runs with -j 1 per file; parallelism comes from the
file level (MAX_CONCURRENT_OCR). Several concurrent runs with -j 4 have
repeatedly OOM-killed the managed instance.

Robustness: during the OCR run and during blocking downloads/uploads,
activity heartbeats are sent regularly, so a worker restart (rollout, crash)
is detected within heartbeat_timeout and the activity is retried, instead of
waiting silently until start_to_close_timeout. Every OCR run is logged with
duration and result.

This module has no Nextcloud and no workflow dependency. Callers are
pdf-scanner-processor (scan analysis) and pdf-ocr (generic single-PDF/folder
processor).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Callable
from typing import Any, cast

from mistralai.workflows import activity_heartbeat

from worker.workflows.util.pdf_ops import PDF_PARSE_TIMEOUT_S, extract_texts

# default Tesseract languages for OCR (env-overridable via the workflow input)
OCR_LANGUAGES = "deu+eng"
# ocrmypdf --rotate-pages threshold in degrees; below this a page is kept as scanned
OCR_ROTATE_THRESHOLD = "5"
OCR_JOBS = "1"  # pages serially per file: parallelism comes from the file level; protects small instances from OOM
# max runtime of one ocrmypdf run before it is killed (large scans can take minutes)
OCR_SUBPROCESS_TIMEOUT_S = 1800
# stderr/stdout chars kept in an OCR error result (enough to diagnose, small enough for reports)
OCR_ERROR_CHARS = 500
# heartbeat cadence during long subprocesses; crash detection within heartbeat_timeout (120 s)
HEARTBEAT_INTERVAL_S = 30

logger = logging.getLogger("worker.workflows.util.ocr")


def read_text_info(pdf_path: str) -> dict[str, Any]:
    """Reads page count, page texts and the text-layer flag of a local PDF.

    Args:
        pdf_path (str): Local path of the PDF.

    Returns:
        dict[str, Any]: Dict with pages (list of per-page texts), page_count (int) and has_text
        (True when at least one page has non-whitespace text).
    """
    pages, page_count = extract_texts(pdf_path)
    return {
        "pages": pages,
        "page_count": page_count,
        "has_text": any(page.strip() for page in pages),
    }


async def read_text_info_bounded(pdf_path: str) -> dict[str, Any]:
    """read_text_info in a worker thread with a PDF_PARSE_TIMEOUT_S deadline.

    Keeps the event loop (and the activity heartbeats) responsive while an
    untrusted PDF is parsed. Raises TimeoutError when the parse exceeds the
    deadline and ValueError from extract_texts (encrypted or over the caps).

    Args:
        pdf_path (str): Local path of the PDF.

    Returns:
        dict[str, Any]: The read_text_info result.
    """
    return await asyncio.wait_for(
        asyncio.to_thread(read_text_info, pdf_path), timeout=PDF_PARSE_TIMEOUT_S
    )


def render_pdf_pages(
    pdf_path: str,
    pages: list[int],
    max_px: int = 4000,
    dpi: int = 300,
    jpeg_quality: int = 85,
) -> dict[int, bytes]:
    """Renders the given 1-based pages of a PDF to JPEG bytes (pypdfium2).

    Pages render at dpi (default 300 dpi: A4 -> 2480 x 3508 px, the resolution
    handwriting needs to be readable); the longest edge is still capped at
    max_px as a safety net for oversized pages, which keeps the base64 payload
    bounded. JPEG q85 keeps 300 dpi scans small where PNG would balloon.
    Used by the vision OCR fallback (pdf-vision / vision-ocr-pass).

    Args:
        pdf_path (str): Local path of the PDF.
        pages (list[int]): 1-based page numbers to render.
        max_px (int): Maximum length of the longest page edge in pixels.
        dpi (int): Render resolution; scale = dpi / 72 (PDF points are 1/72 inch).
        jpeg_quality (int): JPEG encoder quality (1-100).

    Returns:
        dict[int, bytes]: Dict mapping page number to JPEG bytes; out-of-range pages are skipped.
    """
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf_path)
    try:
        out: dict[int, bytes] = {}
        for page_number in pages:
            index = page_number - 1
            if index < 0 or index >= len(doc):
                continue
            page = doc[index]
            width, height = page.get_size()
            scale = dpi / 72.0
            if max(width, height):
                scale = min(scale, max_px / max(width, height))
            bitmap = page.render(scale=scale)
            out[page_number] = _pil_to_jpeg(bitmap, jpeg_quality)
        return out
    finally:
        doc.close()


def _pil_to_jpeg(bitmap: Any, quality: int) -> bytes:
    """Converts a pypdfium2 bitmap to JPEG bytes.

    Args:
        bitmap (Any): The rendered page bitmap (result of page.render()).
        quality (int): JPEG encoder quality (1-100).

    Returns:
        bytes: JPEG-encoded image bytes (RGB).
    """
    import io

    pil_image = bitmap.to_pil().convert("RGB")
    buffer = io.BytesIO()
    pil_image.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def build_ocr_command(
    input_path: str,
    output_path: str,
    languages: str = OCR_LANGUAGES,
    rotate: bool = True,
    deskew: bool = True,
    jobs: str = OCR_JOBS,
    *,
    force: bool = False,
) -> list[str]:
    """Builds the ocrmypdf invocation; rotate and deskew are options of the same pass.

    Args:
        input_path (str): Local input PDF.
        output_path (str): Local output PDF.
        languages (str): Tesseract language codes, e.g. "deu+eng".
        rotate (bool): Add --rotate-pages (threshold OCR_ROTATE_THRESHOLD degrees).
        deskew (bool): Add --deskew.
        jobs (str): -j value (pages per file; "1" - parallelism is at file level).
        force (bool): Add --mode force (re-OCR even with an existing text layer).

    Returns:
        list[str]: The command as an argv list, ready for create_subprocess_exec.
    """
    command = ["ocrmypdf", "-l", languages, "--output-type", "pdf", "-j", jobs, "-q"]
    if rotate:
        command += ["--rotate-pages", "--rotate-pages-threshold", OCR_ROTATE_THRESHOLD]
    if deskew:
        command += ["--deskew"]
    if force:
        command += ["--mode", "force"]
    command += [input_path, output_path]
    return command


async def run_with_heartbeat[T](
    blocking: Callable[..., T],
    *args: Any,
    detail: dict[str, Any] | None = None,
    **kwargs: Any,
) -> T:
    """Runs a blocking call in a thread while heartbeating.

    If the worker process dies in between, the heartbeat stops and Temporal
    detects the task loss after heartbeat_timeout instead of only after
    start_to_close_timeout.

    Args:
        blocking (Callable[..., T]): The blocking callable to run in a thread.
        *args (Any): Positional arguments for blocking.
        detail (dict[str, Any] | None): Heartbeat payload (dict); defaults to an empty dict.
        **kwargs (Any): Keyword arguments for blocking.

    Returns:
        T: The return value of blocking.
    """
    payload = detail or {}
    stop = asyncio.Event()

    async def beat() -> None:
        """Send activity heartbeats until the stop event is set."""
        while not stop.is_set():
            activity_heartbeat(payload)
            try:
                await asyncio.wait_for(stop.wait(), HEARTBEAT_INTERVAL_S)
            except TimeoutError:
                pass

    beater = asyncio.create_task(beat())
    try:
        return await asyncio.to_thread(blocking, *args, **kwargs)
    finally:
        stop.set()
        beater.cancel()
        try:
            await beater
        except asyncio.CancelledError:
            pass


async def run_ocrmypdf(
    input_path: str,
    output_path: str,
    languages: str = OCR_LANGUAGES,
    rotate: bool = True,
    deskew: bool = True,
    jobs: str = OCR_JOBS,
    timeout_s: int = OCR_SUBPROCESS_TIMEOUT_S,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Runs ocrmypdf with heartbeats and logs duration and result.

    Args:
        input_path (str): Local input PDF.
        output_path (str): Local output PDF (written by ocrmypdf).
        languages (str): Tesseract language codes.
        rotate (bool): Enable --rotate-pages.
        deskew (bool): Enable --deskew.
        jobs (str): -j value (pages per file).
        timeout_s (int): Max runtime in seconds before the process is killed.
        force (bool): --mode force (re-OCR even with an existing text layer).

    Returns:
        dict[str, Any]: Dict {"ok": bool, "error": str | None}; on failure error holds the
        trimmed ocrmypdf stderr (max OCR_ERROR_CHARS characters).
    """
    command = build_ocr_command(
        input_path, output_path, languages, rotate, deskew, jobs, force=force
    )
    base = os.path.basename(input_path)
    logger.info(
        "ocr start: %s (languages=%s rotate=%s deskew=%s)",
        base,
        languages,
        rotate,
        deskew,
    )
    started = time.monotonic()
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        logger.error("ocr failed: ocrmypdf not installed (%s)", base)
        return {"ok": False, "error": "ocrmypdf is not installed in the worker image"}
    stderr_task = asyncio.create_task(cast("asyncio.StreamReader", proc.stderr).read())
    while True:
        try:
            await asyncio.wait_for(proc.wait(), HEARTBEAT_INTERVAL_S)
            break
        except TimeoutError:
            elapsed = time.monotonic() - started
            if elapsed >= timeout_s:
                proc.kill()
                await proc.wait()
                logger.error("ocr aborted: timeout after %ss (%s)", int(elapsed), base)
                return {"ok": False, "error": f"ocrmypdf timeout after {int(elapsed)}s"}
            activity_heartbeat(
                {"phase": "ocr", "file": base, "elapsed_s": int(elapsed)}
            )
    detail = " ".join((await stderr_task or b"").decode("utf-8", "replace").split())
    duration = time.monotonic() - started
    if proc.returncode != 0 or not os.path.exists(output_path):
        logger.error(
            "ocr failed: %s after %.1fs (rc=%s): %s",
            base,
            duration,
            proc.returncode,
            detail[:OCR_ERROR_CHARS],
        )
        return {
            "ok": False,
            "error": f"ocrmypdf exit code {proc.returncode}: {detail[:OCR_ERROR_CHARS]}",
        }
    logger.info(
        "ocr done: %s (%.1fs, %d bytes)", base, duration, os.path.getsize(output_path)
    )
    return {"ok": True, "error": None}
