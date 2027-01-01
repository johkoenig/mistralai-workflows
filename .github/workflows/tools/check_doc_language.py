# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Verify that authoritative developer documentation is English (EG-DOC-11).

English is the authoritative language for developer-facing documentation. This
check scans git-tracked Markdown documents at the repository root and below
``docs/`` and fails when a document is clearly written in another language.
The detection is a stopword heuristic: it fails only when German marker words
clearly dominate and the document carries enough text for a reliable signal.
Supplementary translations (file names with a language suffix such as
``README.de.md``) are skipped, and short documents without enough signal are
skipped instead of guessed.

Usage:
    python3 .github/workflows/tools/check_doc_language.py
"""

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
WORD = re.compile(r"[A-Za-zÄÖÜäöüß]+")
TRANSLATION_SUFFIX = re.compile(r"\.[a-z]{2}\.md$")
MIN_WORDS = 20
MIN_GERMAN_MARKERS = 3

EN_MARKERS = frozenset(
    {
        "the", "and", "is", "are", "was", "were", "be", "been", "to", "of", "for", "with", "this", "that",
        "these", "those", "it", "its", "not", "but", "can", "must", "should", "each", "every", "all", "any",
        "into", "over", "under", "between", "about", "from", "has", "have", "had", "will", "would", "shall",
        "may", "do", "does", "did",
    }
)
DE_MARKERS = frozenset(
    {
        "der", "die", "das", "den", "dem", "des", "und", "ist", "sind", "war", "waren", "mit", "für", "von",
        "zu", "im", "am", "ein", "eine", "einer", "einen", "einem", "eines", "nicht", "auch", "sich", "wird",
        "werden", "hat", "haben", "als", "bei", "nach", "über", "unter", "zwischen", "dieser", "diese",
        "dieses", "sowie", "bzw", "außerdem",
    }
)


def marker_counts(text: str) -> tuple[int, int]:
    """Count English and German marker words in a text.

    Args:
        text (str): Document content to analyze.

    Returns:
        tuple[int, int]: (english markers, german markers) found in the text.
    """
    words = [match.group(0).lower() for match in WORD.finditer(text)]
    english = sum(1 for word in words if word in EN_MARKERS)
    german = sum(1 for word in words if word in DE_MARKERS)
    return english, german


def is_clearly_non_english(text: str) -> bool:
    """Return True when a text is clearly dominated by German marker words.

    Args:
        text (str): Document content to classify.

    Returns:
        bool: True only with enough words, at least three German markers, and
            more German than English markers; everything else is not flagged.
    """
    words = WORD.findall(text)
    if len(words) < MIN_WORDS:
        return False
    english, german = marker_counts(text)
    return german >= MIN_GERMAN_MARKERS and german > english


def is_translation(name: str) -> bool:
    """Return True when a file name marks a supplementary translation.

    Args:
        name (str): Repository-relative POSIX path of the Markdown file.

    Returns:
        bool: True for names with a two-letter language suffix such as
            ``README.de.md``.
    """
    return TRANSLATION_SUFFIX.search(name) is not None


def in_authoritative_scope(name: str) -> bool:
    """Return True when a Markdown file is authoritative developer documentation.

    Args:
        name (str): Repository-relative POSIX path of the Markdown file.

    Returns:
        bool: True for root-level documents and documents below ``docs/``;
            False for the rule catalog, templates, and other locations.
    """
    return "/" not in name or name.startswith("docs/")


def main() -> int:
    """Scan authoritative Markdown documents for non-English content.

    Returns:
        int: 0 when no authoritative document is clearly non-English, 1 on
            findings, 2 on git failure.
    """
    result = subprocess.run(["git", "ls-files", "*.md"], capture_output=True, text=True, cwd=REPO_ROOT)
    if result.returncode != 0:
        print(f"ERROR: git failed: {result.stderr.strip()}")
        return 2
    failures = 0
    scanned = 0
    for name in result.stdout.split():
        if not in_authoritative_scope(name) or is_translation(name):
            continue
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        scanned += 1
        if is_clearly_non_english(text):
            print(f"ERROR: {name}: authoritative document appears non-English (EG-DOC-11)")
            failures += 1
    if failures:
        return 1
    print(f"Authoritative documentation is English in {scanned} documents (EG-DOC-11).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
