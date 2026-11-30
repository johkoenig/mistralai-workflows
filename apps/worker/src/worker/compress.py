"""Ghostscript compression pipeline for scanned PDFs (used by pdf-compress).

Profiles differ in JPEG quality (QFactor) and color handling ABOVE the
downsampling floor, never in the floor itself: no image is ever downsampled
below 300 dpi by any profile (owner decision 2026-11-30). Compression gains
come from downsampling above 300 dpi, JPEG quality and PNG quantization,
never from degrading the OCR-safe baseline - Tesseract works at ~300 dpi, so
every compressed PDF stays fully OCR- and vision-capable. Ghostscript only
downsamples images whose resolution is ABOVE the target, so images at or
below 300 dpi are left at their original resolution (only re-encoded).

PDF/A conversion is a separate switch (pdfa=true), not a profile: it has a
different failure mode and a failed conversion must leave the original
untouched (the caller only replaces the file after a successful run).

Robustness: like the OCR pipeline, long gs runs send activity heartbeats, so
a worker restart is detected within heartbeat_timeout and the activity is
retried instead of waiting silently until start_to_close_timeout.

This module has no Nextcloud and no workflow dependency.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any, cast

from mistralai.workflows import activity_heartbeat

logger = logging.getLogger("worker.compress")

# Hard floor: no profile may downsample below this (see module docstring).
MIN_DPI_FLOOR = 300

GS_SUBPROCESS_TIMEOUT_S = 1800
GS_ERROR_CHARS = 500
HEARTBEAT_INTERVAL_S = 30

# Profiles: everything ABOVE the 300 dpi floor. "archive" keeps high JPEG
# quality and lossless-ish CCITT for mono (text); "web" trades quality for
# size. Both downsample only above 300 dpi.
COMPRESS_PROFILES: dict[str, dict[str, Any]] = {
    "archive": {
        "jpegq": "85",
        "mono_filter": "/CCITTFaxEncode",
        "color_conversion": "LeaveColorUnchanged",
    },
    "web": {
        "jpegq": "60",
        # DCTEncode is only valid for color/gray images; mono (text) stays
        # CCITT in every profile - lossless and small for scans anyway
        "mono_filter": "/CCITTFaxEncode",
        "color_conversion": "RGB",
    },
}

DEFAULT_PROFILE = "archive"

VISION_FLAG_KEY = "/VisionOcrPass"


def build_gs_command(
    profile: str, in_path: str, out_path: str, pdfa: bool = False
) -> list[str]:
    """Ghostscript pdfwrite command for one file; raises KeyError on unknown profile."""
    if profile not in COMPRESS_PROFILES:
        raise KeyError(
            f"unknown profile {profile!r}; available: {sorted(COMPRESS_PROFILES)}"
        )
    cfg = COMPRESS_PROFILES[profile]
    command = [
        "gs",
        "-dBATCH",
        "-dNOPAUSE",
        "-dQUIET",
        "-sDEVICE=pdfwrite",
        "-dCompatibilityLevel=1.7",
        # downsampling floor: 300 dpi in every profile, never below
        "-dDownsampleColorImages=true",
        "-dDownsampleGrayImages=true",
        "-dDownsampleMonoImages=true",
        f"-dColorImageResolution={MIN_DPI_FLOOR}",
        f"-dGrayImageResolution={MIN_DPI_FLOOR}",
        f"-dMonoImageResolution={MIN_DPI_FLOOR}",
        "-dAutoFilterColorImages=false",
        "-dAutoFilterGrayImages=false",
        "-dColorImageFilter=/DCTEncode",
        "-dGrayImageFilter=/DCTEncode",
        f"-dMonoImageFilter={cfg['mono_filter']}",
        f"-dJPEGQ={cfg['jpegq']}",
        # string form (-s...) for ColorConversionStrategy: the name form needs
        # /DeviceRGB-style values and /RGB is rejected with exit 255 on gs 10
        f"-sColorConversionStrategy={cfg['color_conversion']}",
    ]
    if pdfa:
        # PDF/A is a separate flag, not a profile: different failure modes.
        # NOSAFER lets gs read its bundled ICC profiles (SAFER blocks them).
        command += [
            "-dNOSAFER",
            "-dPDFA=3",
            "-dPDFACompatibilityPolicy=1",
            "-sColorConversionStrategy=RGB",
        ]
    command += ["-sOutputFile=" + out_path, in_path]
    return command


async def run_gs(
    command: list[str],
    out_path: str,
    base: str = "",
    timeout_s: int = GS_SUBPROCESS_TIMEOUT_S,
) -> dict[str, Any]:
    """Runs the gs command with heartbeats; returns {"ok": bool, "error": ...}."""
    name = base or os.path.basename(out_path)
    logger.info("gs start: %s (%s)", name, " ".join(command[1:6]))
    started = time.monotonic()
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        logger.error("gs failed: ghostscript not installed (%s)", name)
        return {
            "ok": False,
            "error": "ghostscript is not installed in the worker image",
        }
    stderr_task = asyncio.create_task(cast("asyncio.StreamReader", proc.stderr).read())
    stdout_task = asyncio.create_task(cast("asyncio.StreamReader", proc.stdout).read())
    while True:
        try:
            await asyncio.wait_for(proc.wait(), HEARTBEAT_INTERVAL_S)
            break
        except TimeoutError:
            elapsed = time.monotonic() - started
            if elapsed >= timeout_s:
                proc.kill()
                await proc.wait()
                logger.error("gs aborted: timeout after %ss (%s)", int(elapsed), name)
                return {
                    "ok": False,
                    "error": f"ghostscript timeout after {int(elapsed)}s",
                }
            activity_heartbeat(
                {"phase": "compress", "file": name, "elapsed_s": int(elapsed)}
            )
    stderr_text = (await stderr_task or b"").decode("utf-8", "replace")
    stdout_text = (await stdout_task or b"").decode("utf-8", "replace")
    detail = " ".join((stderr_text + " " + stdout_text).split())
    duration = time.monotonic() - started
    ok = proc.returncode == 0 and os.path.exists(out_path)
    if ok:
        logger.info("gs done: %s in %.1fs", name, duration)
    else:
        logger.error(
            "gs failed rc=%s: %s (%s)", proc.returncode, detail[:GS_ERROR_CHARS], name
        )
    return {
        "ok": ok,
        "error": None
        if ok
        else (detail[:GS_ERROR_CHARS] or f"gs exit code {proc.returncode}"),
    }


def should_replace(size_before: int, size_after: int, min_savings: float) -> bool:
    """True when the compressed file is meaningfully smaller (min_savings fraction)."""
    if size_before <= 0:
        return True
    return size_after <= size_before * (1.0 - min_savings)


def read_vision_flag(pdf_path: str) -> dict[str, Any] | None:
    """The /VisionOcrPass metadata flag of a PDF (None when absent)."""
    import pikepdf

    with pikepdf.open(pdf_path) as pdf:
        raw = pdf.docinfo.get(VISION_FLAG_KEY)
        if raw is None:
            return None
        try:
            parsed: dict[str, Any] = json.loads(str(raw))
            return parsed
        except (ValueError, TypeError):
            return {"raw": str(raw)}


def write_vision_flag(pdf_path: str, out_path: str, flag: dict[str, Any]) -> None:
    """Writes the /VisionOcrPass metadata flag into out_path (pikepdf)."""
    import pikepdf

    with pikepdf.open(pdf_path) as pdf:
        pdf.docinfo[VISION_FLAG_KEY] = json.dumps(flag, ensure_ascii=False)
        pdf.save(out_path)


def reapply_vision_flag(src_path: str, compressed_path: str, out_path: str) -> bool:
    """Re-apply the vision flag after compression (gs may drop the /Info dict).

    Returns True when a flag was present and re-applied.
    """
    flag = read_vision_flag(src_path)
    if flag is None:
        return False
    write_vision_flag(compressed_path, out_path, flag)
    return True
