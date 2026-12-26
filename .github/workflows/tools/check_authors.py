# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Verify that AUTHORS.md names every human contributor (EG-LAW-20).

Resolves every human git identity through one deterministic offline hierarchy:

1. GitHub handle — derived offline from either GitHub noreply email format
   (`{id}+{handle}@users.noreply.github.com` or `{handle}@users.noreply.github.com`),
   matched case-insensitively against the handles in AUTHORS.md. An unknown or
   ambiguous handle fails immediately without name fallback.
2. Exact name — Unicode NFC full display name, case-sensitive, unique candidate wins.
3. Case-insensitive name — full display name after `casefold()`, unique candidate wins.
4. Umlaut-normalized name — trim and collapse whitespace, map `ä → ae`, `ö → oe`,
   `ü → ue`, then `casefold()`. `ß` remains unchanged. Unique candidate wins.
5. Unresolved — fail closed with an actionable error.

AUTHORS.md entries are parsed into display names and handles; the check never
searches raw file text with regular expressions. Name fallbacks are a pragmatic
textual correspondence, not proof of email ownership; this limitation is explicit.

Non-human authors are filtered out: bot accounts (name containing `[bot]`) and
AI tool authors (email at the AI tool domain or known AI tool names) are tools,
not persons, and are not listed in AUTHORS.md.

Usage:
    python3 .github/workflows/tools/check_authors.py

Note: requires full git history (CI: actions/checkout with fetch-depth: 0).
"""

import re
import subprocess
import sys
import unicodedata
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
AUTHORS_FILE = "AUTHORS.md"
AI_TOOL_NAMES = frozenset({"Mistral Vibe", "Vibe Nuage Agent"})
AI_TOOL_EMAIL_DOMAIN = "@mistral.ai"

# GitHub noreply email formats:
#   {id}+{handle}@users.noreply.github.com
#   {handle}@users.noreply.github.com
NOREPLY_PATTERNS = [
    re.compile(r"^\d+\+([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)@users\.noreply\.github\.com$", re.IGNORECASE),
    re.compile(r"^([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)@users\.noreply\.github\.com$", re.IGNORECASE),
]

# AUTHORS.md entry: `- Display Name ([@handle](https://github.com/handle))` or `- Display Name`
ENTRY_PATTERN = re.compile(
    r"^\s*[-*]\s+(?P<name>.+?)\s*(?:\(\[\@(?P<handle>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)\]\(https://github\.com/[A-Za-z0-9-]+\)\))?\s*$"
)

UMLAUT_MAP = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"})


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


def derive_handle(email: str) -> str | None:
    """Derive a GitHub handle from a noreply email address, offline.

    Args:
        email (str): Git author email address.

    Returns:
        str | None: The handle in original case, or None when no noreply format matches.
    """
    for pattern in NOREPLY_PATTERNS:
        match = pattern.match(email.strip())
        if match:
            return match.group(1)
    return None


def parse_authors_md(text: str) -> list[tuple[str, str | None]]:
    """Parse AUTHORS.md entries into (display name, handle) pairs.

    Args:
        text (str): Content of AUTHORS.md.

    Returns:
        list[tuple[str, str | None]]: (display name, GitHub handle or None) per entry.
    """
    entries = []
    for line in text.splitlines():
        match = ENTRY_PATTERN.match(line)
        if match:
            name = unicodedata.normalize("NFC", match.group("name").strip())
            handle = match.group("handle")
            entries.append((name, handle))
    return entries


def normalize_umlaut(name: str) -> str:
    """Normalize a name for the umlaut fallback stage.

    Trims and collapses whitespace, maps ä→ae, ö→oe, ü→ue, then applies casefold().
    ß and all other characters remain unchanged (ß is protected from casefold's ß→ss mapping).

    Args:
        name (str): Full display name.

    Returns:
        str: Normalized comparison key.
    """
    collapsed = " ".join(name.split())
    # Protect ß from casefold()'s ß→ss mapping by replacing it with a placeholder
    protected = collapsed.replace("ß", "\x00").replace("ẞ", "\x01")
    result = protected.translate(UMLAUT_MAP).casefold()
    return result.replace("\x00", "ß").replace("\x01", "ß")


def mask_email(email: str) -> str:
    """Mask an email address for error output.

    Args:
        email (str): Email address to mask.

    Returns:
        str: Masked address showing only the domain.
    """
    if "@" in email:
        domain = email.split("@", 1)[1]
        return f"***@{domain}"
    return "***"


def resolve_identity(
    name: str,
    email: str,
    entries: Sequence[tuple[str, str | None]],
) -> tuple[str, tuple[str, str | None] | None, list[tuple[str, str | None]]]:
    """Resolve one git identity through the hierarchical matcher.

    Args:
        name (str): Git author display name.
        email (str): Git author email address.
        entries (Sequence[tuple[str, str | None]]): Parsed AUTHORS.md entries.

    Returns:
        tuple[str, tuple[str, str | None] | None, list[tuple[str, str | None]]]:
            (stage, matched entry or None, candidate entries for error reporting).
            Stage is one of "handle", "exact", "casefold", "umlaut", "unresolved".
            On ambiguity, candidates lists all conflicting entries.
    """
    handle = derive_handle(email)

    # Stage 1: GitHub handle (case-insensitive)
    if handle is not None:
        handle_lower = handle.casefold()
        candidates = [e for e in entries if e[1] is not None and e[1].casefold() == handle_lower]
        if len(candidates) == 1:
            return ("handle", candidates[0], [])
        if len(candidates) > 1:
            return ("handle-ambiguous", None, candidates)
        # Unknown handle: fail immediately, no name fallback
        return ("handle-unknown", None, [])

    # Stage 2: Exact name (Unicode NFC, case-sensitive)
    name_nfc = unicodedata.normalize("NFC", name)
    candidates = [e for e in entries if e[0] == name_nfc]
    if len(candidates) == 1:
        return ("exact", candidates[0], [])
    if len(candidates) > 1:
        return ("exact-ambiguous", None, candidates)

    # Stage 3: Case-insensitive name (casefold)
    name_cf = name_nfc.casefold()
    candidates = [e for e in entries if e[0].casefold() == name_cf]
    if len(candidates) == 1:
        return ("casefold", candidates[0], [])
    if len(candidates) > 1:
        return ("casefold-ambiguous", None, candidates)

    # Stage 4: Umlaut-normalized name
    name_um = normalize_umlaut(name_nfc)
    candidates = [e for e in entries if normalize_umlaut(e[0]) == name_um]
    if len(candidates) == 1:
        return ("umlaut", candidates[0], [])
    if len(candidates) > 1:
        return ("umlaut-ambiguous", None, candidates)

    # Stage 5: Unresolved
    return ("unresolved", None, [])


def format_candidates(candidates: list[tuple[str, str | None]]) -> str:
    """Format candidate entries for an ambiguity error message.

    Args:
        candidates (list[tuple[str, str | None]]): Conflicting AUTHORS.md entries.

    Returns:
        str: Human-readable candidate list.
    """
    parts = []
    for name, handle in candidates:
        if handle:
            parts.append(f"'{name}' ([@{handle}])")
        else:
            parts.append(f"'{name}'")
    return ", ".join(parts)


def check_identities(
    authors: Sequence[tuple[str, str]],
    entries: Sequence[tuple[str, str | None]],
) -> tuple[list[str], int]:
    """Check all human git identities against parsed AUTHORS.md entries.

    Args:
        authors (Sequence[tuple[str, str]]): (name, email) pairs from git_authors.
        entries (Sequence[tuple[str, str | None]]): Parsed AUTHORS.md entries.

    Returns:
        tuple[list[str], int]: (error messages, count of resolved human identities).
    """
    errors = []
    resolved = 0
    for name, email in authors:
        if not is_human_author(name, email):
            continue
        stage, matched, candidates = resolve_identity(name, email, entries)
        if matched is not None:
            resolved += 1
            continue
        masked = mask_email(email)
        if stage == "handle-unknown":
            handle = derive_handle(email)
            errors.append(
                f"ERROR: contributor '{name}' ({masked}) has GitHub handle '@{handle}' "
                f"which is not listed in {AUTHORS_FILE} (EG-LAW-20, stage: handle)"
            )
        elif stage == "handle-ambiguous":
            errors.append(
                f"ERROR: contributor '{name}' ({masked}) matches multiple {AUTHORS_FILE} entries "
                f"by handle: {format_candidates(candidates)} (EG-LAW-20, stage: handle, ambiguous)"
            )
        elif stage.endswith("-ambiguous"):
            errors.append(
                f"ERROR: contributor '{name}' ({masked}) is ambiguous in {AUTHORS_FILE}: "
                f"{format_candidates(candidates)} (EG-LAW-20, stage: {stage.removesuffix('-ambiguous')}, ambiguous)"
            )
        else:  # unresolved
            errors.append(
                f"ERROR: contributor '{name}' ({masked}) could not be resolved to any {AUTHORS_FILE} entry "
                f"(EG-LAW-20, stage: unresolved). Add an entry with their display name and GitHub handle."
            )
    return errors, resolved


def main() -> int:
    """Compare the git author history against AUTHORS.md.

    Returns:
        int: 0 when every human contributor is named, 1 on resolution failures or a missing file, 2 on git failure.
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
    entries = parse_authors_md(authors_path.read_text(encoding="utf-8"))
    errors, resolved = check_identities(authors, entries)
    for err in errors:
        print(err)
    if errors:
        return 1
    human_count = sum(1 for name, email in authors if is_human_author(name, email))
    print(f"All {human_count} human contributor(s) are named in {AUTHORS_FILE} (EG-LAW-20).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
