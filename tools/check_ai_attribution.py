# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Check AI attribution consistency in commits (EG-DEV-40).

Rules checked:
1. If a commit credits a known AI tool as Co-Author (Co-Authored-By trailer),
   an "AI: <model>" line must be present in the commit message.
2. If the commit Author (git metadata) is a known AI tool, an "AI: <model>"
   line must be present and a Co-Authored-By trailer must name the human
   operator.
3. If an "AI: <model>" line is present, a known AI tool must be named as
   Author (metadata) or Co-Author (trailer).

Adapted from the engineering-guidelines reference implementation (v1.3.0,
tools/check_ai_attribution.py) with this repository's SPDX headers and
docstring style; the validation logic is unchanged.

Usage:
    python3 tools/check_ai_attribution.py <base-sha> <head-sha>
    python3 tools/check_ai_attribution.py HEAD~3 HEAD
"""

import re
import subprocess
import sys

# Known AI tool email patterns (domain-based matching)
AI_TOOL_PATTERNS = [
    r"vibe@mistral\.ai",  # Mistral Vibe
    r"copilot@github\.com",  # GitHub Copilot
    r"noreply@anthropic\.com",  # Claude / Anthropic
    r"noreply@openai\.com",  # OpenAI
]

# Known AI tool name patterns (for Author and Co-Authored-By name fields)
AI_TOOL_NAMES = [
    r"Mistral Vibe",
    r"GitHub Copilot",
    r"Claude",
    r"ChatGPT",
    r"Cursor",
    r"Windsurf",
    r"Vibe Nuage Agent",
]


def get_commits(base_sha: str, head_sha: str) -> list[tuple[str, str, str]]:
    """Return (author name, author email, message) for commits in the range.

    Args:
        base_sha: Revision the range starts from (exclusive).
        head_sha: Revision the range ends at (inclusive).

    Returns:
        One tuple per commit in ``base_sha..head_sha``; malformed records are
        skipped.
    """
    result = subprocess.run(
        ["git", "log", "--format=%an%x1f%ae%x1f%B%x1e", f"{base_sha}..{head_sha}"],
        capture_output=True,
        text=True,
        check=True,
    )
    commits = []
    for record in result.stdout.split("\x1e"):
        if not record.strip():
            continue
        parts = record.split("\x1f", 2)
        if len(parts) != 3:
            continue
        name, email, message = parts
        commits.append((name.strip(), email.strip(), message.strip()))
    return commits


def matches_ai_tool(name: str, email: str) -> bool:
    """Return whether a name/email pair belongs to a known AI tool.

    Args:
        name: Author or trailer name.
        email: Author or trailer email.

    Returns:
        True when any known tool pattern matches name or email.
    """
    for pattern in AI_TOOL_PATTERNS:
        if re.search(pattern, email, re.IGNORECASE):
            return True
    for pattern in AI_TOOL_NAMES:
        if re.search(pattern, name, re.IGNORECASE):
            return True
    return False


def has_ai_coauthor(message: str) -> bool:
    """Return whether the message credits a known AI tool as Co-Author.

    Args:
        message: Full commit message.

    Returns:
        True when a Co-Authored-By trailer names a known AI tool.
    """
    coauthor_pattern = re.compile(r"Co-Authored-By:\s*(.+?)\s*<(.+?)>", re.IGNORECASE)
    for match in coauthor_pattern.finditer(message):
        if matches_ai_tool(match.group(1), match.group(2)):
            return True
    return False


def has_any_coauthor(message: str) -> bool:
    """Return whether the message has any Co-Authored-By trailer.

    Args:
        message: Full commit message.

    Returns:
        True when at least one Co-Authored-By trailer exists.
    """
    return bool(re.search(r"^Co-Authored-By:", message, re.MULTILINE | re.IGNORECASE))


def has_ai_model_line(message: str) -> bool:
    """Return whether the message has an "AI: <model>" line.

    Args:
        message: Full commit message.

    Returns:
        True when a line starts with ``AI:`` followed by a model name.
    """
    return bool(re.search(r"^AI:\s*\S+", message, re.MULTILINE | re.IGNORECASE))


def main() -> int:
    """Check attribution consistency for the revision range given as arguments.

    Returns:
        0 when every commit in the range satisfies EG-DEV-40, 1 on
        violations or invalid usage.
    """
    if len(sys.argv) != 3:
        print("Usage: check_ai_attribution.py <base-sha> <head-sha>")
        return 1

    base_sha, head_sha = sys.argv[1], sys.argv[2]
    commits = get_commits(base_sha, head_sha)

    errors = 0
    for author_name, author_email, msg in commits:
        first_line = msg.splitlines()[0] if msg.splitlines() else ""
        short_msg = first_line[:72]
        author_is_ai = matches_ai_tool(author_name, author_email)
        has_coauthor = has_ai_coauthor(msg)
        has_model = has_ai_model_line(msg)

        if has_coauthor and not has_model:
            print(
                f"ERROR: Commit has AI Co-Author but no 'AI: <model>' line: {short_msg}"
            )
            errors += 1
        elif author_is_ai and not has_model:
            print(
                "ERROR: Commit has AI tool as Author but no 'AI: <model>' line: "
                f"{short_msg}"
            )
            errors += 1
        elif author_is_ai and not has_any_coauthor(msg):
            print(
                "ERROR: Commit has AI tool as Author but no Co-Authored-By "
                f"trailer: {short_msg}"
            )
            errors += 1
        elif has_model and not has_coauthor and not author_is_ai:
            print(
                "ERROR: Commit has 'AI: <model>' line but no AI tool as Author "
                f"or Co-Author: {short_msg}"
            )
            errors += 1

    if errors > 0:
        print(f"\n{errors} AI attribution error(s) found. See EG-DEV-40.")
        return 1

    print("AI attribution check passed (EG-DEV-40).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
