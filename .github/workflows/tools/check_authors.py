# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors
"""Verify that AUTHORS.md names every human contributor (EG-LAW-20).

Compares the git author history against AUTHORS.md at the repository root:
every human contributor must be named there. Non-human authors are filtered
out: bot accounts (name containing `[bot]`) and AI tool authors (email at the
AI tool domain or known AI tool names) are tools, not persons, and are not
listed in AUTHORS.md (which names contributors with their consent).

Usage:
    python3 .github/workflows/tools/check_authors.py

Note: requires full git history (CI: actions/checkout with fetch-depth: 0).
"""

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
AUTHORS_FILE = "AUTHORS.md"
AI_TOOL_NAMES = frozenset({"Mistral Vibe", "Vibe Nuage Agent"})
AI_TOOL_EMAIL_DOMAIN = "@mistral.ai"


def is_human_author(name: str, email: str) -> bool:
    """Return whether a git author identity belongs to a human person.

    Args:
        name (str): Git author name.
        email (str): Git author email address.

    Returns:
        bool: False for bot accounts and AI tool authors, True for human contributors.
    """
    if "[bot]" in name:
        return False
    if name in AI_TOOL_NAMES or email.lower().endswith(AI_TOOL_EMAIL_DOMAIN):
        return False
    return True


def git_authors(root: Path) -> list[tuple[str, str]]:
    """Return the distinct (name, email) author identities of the full history.

    Args:
        root (Path): Repository root used as the working directory for git.

    Returns:
        list[tuple[str, str]]: Sorted distinct (name, email) pairs of all commit authors.

    Raises:
        RuntimeError: When git log fails.
    """
    result = subprocess.run(
        ["git", "log", "--format=%an%x1f%ae"], capture_output=True, text=True, cwd=root
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "git log failed")
    authors = set()
    for line in result.stdout.splitlines():
        name, _, email = line.partition("\x1f")
        if name.strip():
            authors.add((name.strip(), email.strip()))
    return sorted(authors)


def missing_authors(authors: list[tuple[str, str]], authors_text: str) -> list[str]:
    """Return human contributors not named in the AUTHORS.md content.

    Args:
        authors (list[tuple[str, str]]): (name, email) pairs from git_authors.
        authors_text (str): Content of AUTHORS.md.

    Returns:
        list[str]: Names of human contributors missing from AUTHORS.md.
    """
    missing = []
    for name, _email in authors:
        if not is_human_author(name, _email):
            continue
        pattern = re.compile(r"(?<![-\w])" + re.escape(name) + r"(?![-\w])")
        if not pattern.search(authors_text):
            missing.append(name)
    return missing


def main() -> int:
    """Compare the git author history against AUTHORS.md.

    Returns:
        int: 0 when every human contributor is named, 1 on missing names or a missing file, 2 on git failure.
    """
    authors_path = REPO_ROOT / AUTHORS_FILE
    if not authors_path.is_file():
        print(f"ERROR: {AUTHORS_FILE} is missing (EG-LAW-20)")
        return 1
    try:
        authors = git_authors(REPO_ROOT)
    except RuntimeError as error:
        print(f"ERROR: git failed: {error}")
        return 2
    missing = missing_authors(authors, authors_path.read_text(encoding="utf-8"))
    for name in missing:
        print(f"ERROR: contributor '{name}' is not named in {AUTHORS_FILE} (EG-LAW-20)")
    if missing:
        return 1
    human_count = sum(1 for name, email in authors if is_human_author(name, email))
    print(f"All {human_count} human contributor(s) are named in {AUTHORS_FILE} (EG-LAW-20).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
