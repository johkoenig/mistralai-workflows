# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Verify SPDX headers in comment-capable files (EG-LAW-11).

Every file whose format supports comments carries two SPDX headers naming the
license and the copyright holder. Both tags must appear inside valid comments
in the leading comment block after optional format metadata (shebang, encoding
cookie, frontmatter) and before any code, instruction or content. The license
header precedes the copyright header; the two lines may be contiguous or
separated by a single blank line.

Usage:
    python3 .github/workflows/tools/check_spdx_headers.py

Repo adaptation (documented deviation from the EG 1:1 script, owner decision
2026-12-25, consuming-repo issues #276 and #308): the vendored `.agents/` tree is
byte-identical to the npm package template (protected by a skill-drift gate) and
carries no SPDX headers; it is third-party content and excluded from the check.
"""

import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
LICENSE_TAG = "SPDX-License-Identifier:"
COPYRIGHT_TAG = "SPDX-FileCopyrightText:"

_ENCODING_COOKIE = re.compile(r"^[ \t]*#.*coding[:=][ \t]*[-\w.]+")


@dataclass(frozen=True)
class FormatSpec:
    """Comment syntax and metadata rules for one file format (EG-LAW-11 matrix).

    Attributes:
        line_prefixes (tuple[str, ...]): Prefixes that start a line comment.
        block_pairs (tuple[tuple[str, str], ...]): (open, close) delimiters of block comments.
        metadata_kinds (tuple[str, ...]): Optional metadata allowed before the leading comment block.
    """

    line_prefixes: tuple[str, ...]
    block_pairs: tuple[tuple[str, str], ...]
    metadata_kinds: tuple[str, ...]


_HASH_LINES = FormatSpec(("#",), (), ())
_HASH_SHEBANG = FormatSpec(("#",), (), ("shebang",))
_PY_LINES = FormatSpec(("#",), (), ("shebang", "encoding"))
_JS_LINES = FormatSpec(("//",), (("/*", "*/"),), ("shebang",))
_MD_BLOCK = FormatSpec((), (("<!--", "-->"),), ("frontmatter",))
_MDX_BLOCK = FormatSpec((), (("<!--", "-->"), ("{/*", "*/}")), ("frontmatter",))
_EDITORCONFIG_LINES = FormatSpec(("#", ";"), (), ())

SUFFIX_FORMATS: dict[str, FormatSpec] = {
    ".py": _PY_LINES,
    ".sh": _HASH_SHEBANG,
    ".bash": _HASH_SHEBANG,
    ".yaml": _HASH_LINES,
    ".yml": _HASH_LINES,
    ".toml": _HASH_LINES,
    ".mjs": _JS_LINES,
    ".js": _JS_LINES,
    ".cjs": _JS_LINES,
    ".ts": _JS_LINES,
    ".tsx": _JS_LINES,
    ".md": _MD_BLOCK,
    ".mdx": _MDX_BLOCK,
    ".dockerfile": _HASH_LINES,
}

FILENAME_FORMATS: dict[str, FormatSpec] = {
    "Dockerfile": _HASH_LINES,
    "CODEOWNERS": _HASH_LINES,
    ".gitignore": _HASH_LINES,
    ".dockerignore": _HASH_LINES,
    ".trivyignore": _HASH_LINES,
    ".editorconfig": _EDITORCONFIG_LINES,
}

EXEMPT_SUFFIXES = {".txt", ".json"}
EXEMPT_FILENAMES = {"LICENSE"}


def classify_file(path: str) -> FormatSpec | None:
    """Return the format spec for a repository-relative path, or None when exempt.

    Args:
        path (str): Repository-relative POSIX path of a git-tracked file.

    Returns:
        FormatSpec | None: The format spec for the file, or None when the format
            has no comment syntax or the file is the LICENSE file.
    """
    name = Path(path).name
    if name in EXEMPT_FILENAMES:
        return None
    suffix = Path(path).suffix
    if suffix in EXEMPT_SUFFIXES:
        return None
    if name in FILENAME_FORMATS:
        return FILENAME_FORMATS[name]
    return SUFFIX_FORMATS.get(suffix)


def commentable_files(root: Path) -> list[str]:
    """Return the git-tracked files whose format supports comments.

    Args:
        root (Path): Repository root directory in which to run `git ls-files`.

    Returns:
        list[str]: Repository-relative POSIX paths of tracked comment-capable files.

    Raises:
        RuntimeError: When `git ls-files` fails.
    """
    result = subprocess.run(["git", "ls-files"], capture_output=True, text=True, cwd=root)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "git ls-files failed")
    # Repo adaptation: exclude the vendored .agents/ tree (see module docstring).
    return [
        name
        for name in result.stdout.split()
        if classify_file(name) is not None and not name.startswith(".agents/")
    ]


def _strip_metadata(lines: list[str], spec: FormatSpec) -> int:
    """Return the index of the first line after optional format metadata.

    Args:
        lines (list[str]): All lines of the file.
        spec (FormatSpec): Format spec defining which metadata kinds are allowed.

    Returns:
        int: Index of the first line after shebang, encoding cookie or frontmatter.
    """
    index = 0
    if "shebang" in spec.metadata_kinds and index < len(lines) and lines[index].startswith("#!"):
        index += 1
    if "encoding" in spec.metadata_kinds and index < len(lines) and _ENCODING_COOKIE.match(lines[index]):
        index += 1
    if "frontmatter" in spec.metadata_kinds and index < len(lines) and lines[index].strip() == "---":
        for closing in range(index + 1, len(lines)):
            if lines[closing].strip() == "---":
                index = closing + 1
                break
    return index


def _leading_comment_block(lines: list[str], start: int, spec: FormatSpec) -> list[tuple[int, bool]]:
    """Return (line_index, is_comment) pairs for the leading comment block.

    The block starts at the first comment line at or after `start` and ends at
    the first line that is neither a comment nor a blank line inside the block.

    Args:
        lines (list[str]): All lines of the file.
        start (int): Index of the first line after optional metadata.
        spec (FormatSpec): Format spec defining the accepted comment syntax.

    Returns:
        list[tuple[int, bool]]: (line_index, is_comment) pairs in the block.
    """
    block: list[tuple[int, bool]] = []
    in_block = False
    block_close = ""
    for index in range(start, len(lines)):
        line = lines[index]
        stripped = line.strip()
        if in_block:
            block.append((index, True))
            if block_close in line:
                in_block = False
            continue
        opened = False
        for begin, end in spec.block_pairs:
            position = line.find(begin)
            if position >= 0:
                block.append((index, True))
                if end not in line[position + len(begin) :]:
                    in_block = True
                    block_close = end
                opened = True
                break
        if opened:
            continue
        if any(stripped.startswith(prefix) for prefix in spec.line_prefixes):
            block.append((index, True))
        elif not stripped and block:
            block.append((index, False))
        elif not stripped:
            continue
        else:
            break
    return block


def header_errors(text: str, spec: FormatSpec) -> list[str]:
    """Return the SPDX header violations of one file's content.

    Args:
        text (str): File content to check for SPDX license and copyright headers.
        spec (FormatSpec): Format spec defining comment syntax and metadata rules.

    Returns:
        list[str]: One error per violation (missing, misordered, wrongly separated,
            wrongly positioned, or wrongly styled headers).
    """
    lines = text.splitlines()
    start = _strip_metadata(lines, spec)
    block = _leading_comment_block(lines, start, spec)
    comment_indexes = {index for index, is_comment in block if is_comment}
    license_at = sorted(index for index in comment_indexes if LICENSE_TAG in lines[index])
    copyright_at = sorted(index for index in comment_indexes if COPYRIGHT_TAG in lines[index])
    errors = []
    if not license_at:
        errors.append(f"missing {LICENSE_TAG} header in the leading comment block")
    if not copyright_at:
        errors.append(f"missing {COPYRIGHT_TAG} header in the leading comment block")
    if license_at and copyright_at:
        license_idx, copyright_idx = license_at[0], copyright_at[0]
        if copyright_idx < license_idx:
            errors.append("copyright header appears before the license header")
        elif copyright_idx > license_idx + 2:
            errors.append("license and copyright headers must be contiguous or separated by one blank line")
        elif copyright_idx == license_idx + 2 and lines[license_idx + 1].strip():
            errors.append("only a blank line may separate the two SPDX headers")
    return errors


def main() -> int:
    """Check every comment-capable file for valid SPDX headers.

    Returns:
        int: 0 when all headers are valid or no commentable files exist, 1 on findings, 2 on git failure.
    """
    try:
        files = commentable_files(REPO_ROOT)
    except RuntimeError as git_error:
        print(f"ERROR: git failed: {git_error}")
        return 2
    if not files:
        print("SKIP: no commentable files found (EG-LAW-11).")
        return 0
    failures = 0
    for name in files:
        spec = classify_file(name)
        if spec is None:
            continue
        for error in header_errors((REPO_ROOT / name).read_text(encoding="utf-8"), spec):
            print(f"ERROR: {name}: {error}")
            failures += 1
    if failures:
        return 1
    print(f"SPDX headers valid in {len(files)} files (format matrix enforced, EG-LAW-11).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
