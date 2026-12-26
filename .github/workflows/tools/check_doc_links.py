# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Verify that links in Markdown documentation are valid (EG-DOC-32).

Checks every git-tracked Markdown file: internal file links must resolve,
anchors must match a heading in the target file (GitHub slug rules), and
external links must be well-formed HTTPS or mailto URLs. External targets are
not fetched live, which keeps the check deterministic and network-independent.

Repo adaptation (flagged for owner review, issue #276): the vendored EG rule
catalog under rules/ is excluded - its relative links resolve against the
guideline repository, not the consuming repository (EG issue #165).

Usage:
    python3 .github/workflows/tools/check_doc_links.py
"""

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
INLINE_LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
REF_DEFINITION = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(\S+)", re.M)
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*$", re.M)
EXTERNAL = re.compile(r"^(https?://|mailto:)", re.I)


def slugify(title: str) -> str:
    """Return the GitHub anchor slug for a heading title.

    Args:
        title (str): Heading text without the leading hashes.

    Returns:
        str: Lowercase slug with spaces replaced by dashes.
    """
    slug = re.sub(r"[^\w\- ]", "", title.strip().lower())
    return slug.replace(" ", "-")


def headings_of(text: str) -> set[str]:
    """Return the anchor slugs of all ATX headings in a Markdown document.

    Args:
        text (str): Markdown document content.

    Returns:
        set[str]: Anchor slugs of every heading found in the document.
    """
    return {slugify(match.group(1)) for match in HEADING.finditer(text)}


def link_targets(text: str) -> list[str]:
    """Return all inline link and reference-definition targets of a document.

    Args:
        text (str): Markdown document content.

    Returns:
        list[str]: Targets of inline links and reference definitions, in order of appearance.
    """
    return INLINE_LINK.findall(text) + REF_DEFINITION.findall(text)


def check_file(path: Path, root: Path) -> list[str]:
    """Return link errors for one Markdown file.

    Args:
        path (Path): Markdown file whose links are checked.
        root (Path): Repository root that link targets must stay within.

    Returns:
        list[str]: One error per invalid external link, escaping link, missing target, or missing anchor.
    """
    text = path.read_text(encoding="utf-8")
    errors = []
    for target in link_targets(text):
        if EXTERNAL.match(target):
            if not target.lower().startswith(("https://", "mailto:")):
                errors.append(f"external link must use HTTPS or mailto: {target}")
            continue
        file_part, _, anchor = target.partition("#")
        resolved = (path.parent / file_part).resolve() if file_part else path.resolve()
        try:
            resolved.relative_to(root.resolve())
        except ValueError:
            errors.append(f"link leaves the repository: {target}")
            continue
        if file_part and not resolved.exists():
            errors.append(f"missing link target: {target}")
            continue
        if anchor and resolved.is_file():
            target_text = text if resolved == path.resolve() else resolved.read_text(encoding="utf-8")
            if anchor.lower() not in headings_of(target_text):
                errors.append(f"missing anchor: {target}")
    return errors


def main() -> int:
    """Check all git-tracked Markdown files for valid links.

    Returns:
        int: 0 when all links are valid or no Markdown files exist, 1 on findings, 2 on git failure.
    """
    result = subprocess.run(["git", "ls-files", "*.md", ":(exclude)rules/**"], capture_output=True, text=True, cwd=REPO_ROOT)
    if result.returncode != 0:
        print(f"ERROR: git failed: {result.stderr.strip()}")
        return 2
    files = result.stdout.split()
    if not files:
        print("SKIP: no Markdown files found (EG-DOC-32).")
        return 0
    failures = 0
    for name in files:
        for error in check_file(REPO_ROOT / name, REPO_ROOT):
            print(f"ERROR: {name}: {error}")
            failures += 1
    if failures:
        return 1
    print(f"Documentation links valid in {len(files)} files (EG-DOC-32).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
