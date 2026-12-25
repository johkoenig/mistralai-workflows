# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Verify that no secrets are stored in the repository (EG-SEC-10).

Secrets are provided only via secured channels (platform secrets, runtime
injection); they are never stored in the repository. This check scans every
git-tracked text file for common secret material: private key blocks, platform
token forms (GitHub, AWS, Slack, OpenAI), and generic credential assignments.

A line carrying the pragma `secrets-scan: allow` is exempt — use it only for
synthetic test data, never for real credentials. Matches are reported by file,
line, and pattern name only; the matched text is never printed (log hygiene).

Usage:
    python3 .github/workflows/tools/check_secrets.py

Repo adaptation (documented deviation from the EG 1:1 script, owner decision
2026-12-25, consuming-repo issue #276): the vendored `.agents/` tree is byte-identical
to the npm package template (protected by a skill-drift gate) and cannot carry the
allow pragma; it is third-party content and excluded from the scan.
"""

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
ALLOW_PRAGMA = "secrets-scan: allow"
PATTERNS = {
    "private-key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "github-token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    "aws-access-key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "slack-token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    "openai-key": re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    "generic-assignment": re.compile(
        r"\b(?:api[_-]?key|apikey|secret|password|passwd|access[_-]?token|auth[_-]?token)\b\s*[:=]\s*['\"][^'\"\s]{12,}['\"]",
        re.IGNORECASE,
    ),
}


def check_text(text: str, name: str) -> list[str]:
    """Return secret findings for one file's content (pattern names only).

    Args:
        text (str): File content to scan line by line.
        name (str): Repository-relative POSIX path of the file, used in findings.

    Returns:
        list[str]: One finding per line that matches a secret pattern without the allow pragma.
    """
    errors = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if ALLOW_PRAGMA in line:
            continue
        for pattern_name, pattern in PATTERNS.items():
            if pattern.search(line):
                errors.append(f"{name}:{lineno}: possible {pattern_name} material (EG-SEC-10)")
    return errors


def main() -> int:
    """Scan all git-tracked text files for secret material.

    Returns:
        int: 0 when no secret material is found, 1 on findings, 2 on git failure.
    """
    result = subprocess.run(["git", "ls-files"], capture_output=True, text=True, cwd=REPO_ROOT)
    if result.returncode != 0:
        print(f"ERROR: git failed: {result.stderr.strip()}")
        return 2
    failures = 0
    scanned = 0
    for name in result.stdout.split():
        # Repo adaptation: exclude the vendored .agents/ tree (see module docstring).
        if name.startswith(".agents/"):
            continue
        try:
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary file, no text to scan
        scanned += 1
        for error in check_text(text, name):
            print(f"ERROR: {error}")
            failures += 1
    if failures:
        return 1
    print(f"No secret material found in {scanned} text files (EG-SEC-10).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
