# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""ODF-to-PDF conversion helpers (LibreOffice headless) for the odf area."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, cast

from mistralai.workflows import activity_heartbeat

logger = logging.getLogger("worker.workflows.util.convert")

# ODF text documents and templates covered by odf-text-to-pdf (step 1 of #94)
ODF_TEXT_EXTENSIONS = (".odt", ".ott")
# ODF spreadsheets and templates covered by odf-spreadsheet-to-pdf (step 2 of #94)
ODF_SPREADSHEET_EXTENSIONS = (".ods", ".ots")
# ODF presentations and templates covered by odf-presentation-to-pdf (step 3 of #94)
ODF_PRESENTATION_EXTENSIONS = (".odp", ".otp")

PDF_MAGIC = b"%PDF-"
PDF_HEADER_WINDOW = 1024

SOFFICE_SUBPROCESS_TIMEOUT_S = int(
    os.environ.get("SOFFICE_SUBPROCESS_TIMEOUT_S", "600")
)
SOFFICE_ERROR_CHARS = 2000
HEARTBEAT_INTERVAL_S = 30


def is_odf_text_name(name: str) -> bool:
    """Checks whether a name ends in a supported ODF text extension (.odt/.ott).

    Args:
        name (str): File name to check.

    Returns:
        bool: True when the name ends in .odt or .ott (case insensitive).
    """
    return name.lower().endswith(ODF_TEXT_EXTENSIONS)


def is_odf_spreadsheet_name(name: str) -> bool:
    """Checks whether a name ends in a supported ODF spreadsheet extension (.ods/.ots).

    Args:
        name (str): File name to check.

    Returns:
        bool: True when the name ends in .ods or .ots (case insensitive).
    """
    return name.lower().endswith(ODF_SPREADSHEET_EXTENSIONS)


def is_odf_presentation_name(name: str) -> bool:
    """Checks whether a name ends in a supported ODF presentation extension (.odp/.otp).

    Args:
        name (str): File name to check.

    Returns:
        bool: True when the name ends in .odp or .otp (case insensitive).
    """
    return name.lower().endswith(ODF_PRESENTATION_EXTENSIONS)


def pdf_target_name(name: str) -> str:
    """Maps an ODF file name to its PDF target name (same stem, .pdf extension).

    Args:
        name (str): Source file name, e.g. "Letter.ott".

    Returns:
        str: "Letter.pdf".
    """
    stem = name.rsplit(".", 1)[0] if "." in name else name
    return f"{stem}.pdf"


def looks_like_pdf(path: str) -> bool:
    """Checks the file header for the PDF magic.

    Args:
        path (str): Local file to check.

    Returns:
        bool: True when the first PDF_HEADER_WINDOW bytes contain the PDF magic.
    """
    with open(path, "rb") as handle:
        head = handle.read(PDF_HEADER_WINDOW)
    return PDF_MAGIC in head


def build_soffice_command(src_path: str, out_dir: str) -> list[str]:
    """Builds the LibreOffice headless conversion command for one file.

    Args:
        src_path (str): Local input ODF file.
        out_dir (str): Output directory; soffice writes <stem>.pdf into it.

    Returns:
        list[str]: The command as an argv list.
    """
    return [
        "soffice",
        "--headless",
        "--norestore",
        "--convert-to",
        "pdf",
        "--outdir",
        out_dir,
        src_path,
    ]


async def run_soffice(
    command: list[str],
    out_path: str,
    base: str = "",
    timeout_s: int = SOFFICE_SUBPROCESS_TIMEOUT_S,
) -> dict[str, Any]:
    """Runs a soffice command with heartbeats and logs duration and result.

    Args:
        command (list[str]): The soffice argv (see build_soffice_command).
        out_path (str): Expected output file; a run without it counts as failed.
        base (str): File name for logging; defaults to the basename of out_path.
        timeout_s (int): Max runtime in seconds before the process is killed.

    Returns:
        dict[str, Any]: Dict {"ok": bool, "error": str | None}; on failure error holds the
        trimmed soffice stdout+stderr (max SOFFICE_ERROR_CHARS characters).
    """
    name = base or os.path.basename(out_path)
    started = time.monotonic()
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        logger.error("soffice failed: libreoffice not installed (%s)", name)
        return {
            "ok": False,
            "error": "libreoffice (soffice) is not installed in the worker image",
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
                logger.error(
                    "soffice aborted: timeout after %ss (%s)", int(elapsed), name
                )
                return {
                    "ok": False,
                    "error": f"libreoffice timeout after {int(elapsed)}s",
                }
            activity_heartbeat(
                {"phase": "convert", "file": name, "elapsed_s": int(elapsed)}
            )
    stderr_text = (await stderr_task or b"").decode("utf-8", "replace")
    stdout_text = (await stdout_task or b"").decode("utf-8", "replace")
    detail = " ".join((stderr_text + " " + stdout_text).split())
    duration = time.monotonic() - started
    ok = proc.returncode == 0 and os.path.exists(out_path)
    if ok:
        logger.info("soffice done: %s in %.1fs", name, duration)
    else:
        logger.error(
            "soffice failed rc=%s: %s (%s)",
            proc.returncode,
            detail[:SOFFICE_ERROR_CHARS],
            name,
        )
    return {
        "ok": ok,
        "error": None
        if ok
        else (detail[:SOFFICE_ERROR_CHARS] or f"soffice exit code {proc.returncode}"),
    }
