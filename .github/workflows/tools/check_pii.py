# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Verify that only synthetic data appears in the repository (EG-SEC-11).

No real personal data enters the project: this check scans every git-tracked
text file for personal email addresses and phone numbers. Synthetic domains
(RFC 2606 example domains, GitHub noreply addresses, ``.invalid``) are allowed.
Lines carrying the pragma ``pii-scan: allow`` are exempt for synthetic fixtures,
and lines disclosing AI attribution (known AI tools, Co-Authored-By and
Assisted-by trailers, EG-DEV-40) are exempt as well. Authorship information
stays exempt (EG-SEC-12). Findings name file, line, and pattern only; the
matched personal data is never printed (log hygiene).

Usage:
    python3 .github/workflows/tools/check_pii.py
"""

import re
import subprocess
import sys
from pathlib import Path

import check_ai_attribution

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
ALLOW_PRAGMA = "pii-scan: allow"
SYNTHETIC_DOMAINS = frozenset({"example.com", "example.org", "example.net", "users.noreply.github.com"})
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"\+\d[\d\s()./-]{5,}\d")
AI_MARKERS = [
    *(re.compile(pattern, re.IGNORECASE) for pattern in check_ai_attribution.AI_TOOL_PATTERNS),
    *(re.compile(pattern, re.IGNORECASE) for pattern in check_ai_attribution.AI_TOOL_NAMES),
    re.compile(r"co-authored-by", re.IGNORECASE),
    re.compile(r"assisted-by", re.IGNORECASE),
]


def line_is_exempt(line: str) -> bool:
    """Return True when a line is exempt from the PII scan.

    Args:
        line (str): One line of a repository text file.

    Returns:
        bool: True when the line carries the allow pragma or discloses AI
            attribution (known AI tools or attribution trailers).
    """
    if ALLOW_PRAGMA in line:
        return True
    return any(marker.search(line) for marker in AI_MARKERS)


def email_is_synthetic(email: str) -> bool:
    """Return True when an email address uses a synthetic domain.

    Args:
        email (str): Email address found in a repository file.

    Returns:
        bool: True for RFC 2606 example domains, GitHub noreply addresses, and
            the reserved ``.invalid`` top-level domain.
    """
    domain = email.rsplit("@", 1)[1].lower()
    return domain in SYNTHETIC_DOMAINS or domain.endswith(".invalid")


def phone_is_real(candidate: str) -> bool:
    """Return True when a phone candidate carries a plausible number of digits.

    Args:
        candidate (str): Phone number candidate matched by the phone pattern.

    Returns:
        bool: True when the candidate contains 7 to 15 digits.
    """
    digits = re.sub(r"\D", "", candidate)
    return 7 <= len(digits) <= 15


def find_pii(text: str, name: str) -> list[str]:
    """Return one finding per piece of personal data in one file's content.

    Args:
        text (str): File content to scan line by line.
        name (str): Repository-relative POSIX path of the file, used in findings.

    Returns:
        list[str]: One message per line with a non-synthetic email address or a
            plausible phone number, without exempt lines; matched personal data
            is never included in a finding.
    """
    findings = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if line_is_exempt(line):
            continue
        for match in EMAIL.finditer(line):
            if not email_is_synthetic(match.group(0)):
                findings.append(f"{name}:{lineno}: possible personal email address (EG-SEC-11)")
        for match in PHONE.finditer(line):
            if phone_is_real(match.group(0)):
                findings.append(f"{name}:{lineno}: possible phone number (EG-SEC-11)")
    return findings


def main() -> int:
    """Scan all git-tracked text files for personal data.

    Returns:
        int: 0 when no personal data is found, 1 on findings, 2 on git failure.
    """
    result = subprocess.run(["git", "ls-files"], capture_output=True, text=True, cwd=REPO_ROOT)
    if result.returncode != 0:
        print(f"ERROR: git failed: {result.stderr.strip()}")
        return 2
    failures = 0
    scanned = 0
    for name in result.stdout.split():
        try:
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary file, no text to scan
        scanned += 1
        for finding in find_pii(text, name):
            print(f"ERROR: {finding}")
            failures += 1
    if failures:
        return 1
    print(f"No personal data found in {scanned} text files (EG-SEC-11).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
