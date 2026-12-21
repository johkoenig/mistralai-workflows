# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Check generic SPDX license and copyright headers in first-party files."""

import subprocess
from collections.abc import Iterable
from pathlib import Path

LICENSE_HEADER = "SPDX-License-Identifier: AGPL-3.0-only"
COPYRIGHT_HEADER = "SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors"
HASH_SUFFIXES = frozenset(
    {
        ".py",
        ".pyi",
        ".sh",
        ".bash",
        ".yaml",
        ".yml",
        ".toml",
        ".txt",
        ".dockerfile",
        ".example",
    }
)
HTML_SUFFIXES = frozenset({".md", ".mdx"})
JAVASCRIPT_SUFFIXES = frozenset({".js", ".mjs", ".cjs", ".ts", ".tsx"})
HASH_FILENAMES = frozenset(
    {
        ".dockerignore",
        ".editorconfig",
        ".env.example",
        ".gitattributes",
        ".gitignore",
        ".nxignore",
        ".trivyignore",
        "CODEOWNERS",
        "Dockerfile.worker",
    }
)
EXEMPT_FILENAMES = frozenset({".python-version", "LICENSE", "bun.lock", "uv.lock"})


def comment_style(relative: Path) -> str | None:
    """Return the header comment style for a tracked relative path.

    Args:
        relative: Repository-relative path to classify.

    Returns:
        `hash`, `html`, or `javascript`; None for exempt or comment-free formats.
    """
    if relative.as_posix().startswith(".agents/"):
        return None
    if relative.name == "py.typed" or relative.name in EXEMPT_FILENAMES:
        return None
    suffix = relative.suffix.lower()
    if suffix in HTML_SUFFIXES:
        return "html"
    if suffix in JAVASCRIPT_SUFFIXES:
        return "javascript"
    if suffix in HASH_SUFFIXES or relative.name in HASH_FILENAMES:
        return "hash"
    return None


def expected_header(style: str, value: str) -> str:
    """Render one SPDX value in the requested comment style.

    Args:
        style: Comment style returned by :func:`comment_style`.
        value: SPDX field and value without comment delimiters.

    Returns:
        The complete header line.
    """
    if style == "html":
        return f"<!-- {value} -->"
    if style == "javascript":
        return f"// {value}"
    return f"# {value}"


def header_errors(root: Path, files: Iterable[Path]) -> list[str]:
    """Return missing or non-generic SPDX headers for the supplied files.

    Args:
        root: Repository root containing the files.
        files: Repository-relative paths to inspect.

    Returns:
        Human-readable violations; empty when every required header is present.
    """
    errors: list[str] = []
    for relative in files:
        style = comment_style(relative)
        if style is None:
            continue
        lines = (root / relative).read_text(encoding="utf-8").splitlines()[:10]
        for value in (LICENSE_HEADER, COPYRIGHT_HEADER):
            if expected_header(style, value) not in lines:
                errors.append(f"missing {value}: {relative.as_posix()}")
    return errors


def tracked_files(root: Path) -> list[Path]:
    """Return all Git-tracked files as repository-relative paths.

    Args:
        root: Repository root in which Git runs.

    Returns:
        The tracked paths in Git's output order.
    """
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    return [Path(item.decode("utf-8")) for item in result.stdout.split(b"\0") if item]


def main() -> int:
    """Check all tracked files in the current checkout."""
    root = Path(__file__).resolve().parent.parent.parent
    files = tracked_files(root)
    errors = header_errors(root, files)
    for error in errors:
        print(error)
    if errors:
        return 1
    checked = sum(comment_style(relative) is not None for relative in files)
    print(f"SPDX headers satisfied for {checked} comment-capable files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
