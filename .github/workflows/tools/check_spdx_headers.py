# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Verify SPDX headers in comment-capable files (EG-LAW-11).

Every file whose format supports comments carries two SPDX headers naming the
license and the copyright holder. Both spacings are accepted: the license and
copyright lines may be contiguous or separated by a single blank line. A larger
gap, a non-blank line in between, a wrong order, or a missing tag fails.

Usage:
    python3 .github/workflows/tools/check_spdx_headers.py

Repo adaptation (documented deviation from the EG 1:1 script, owner decision
2026-12-25, consuming-repo issue #276): the vendored `.agents/` tree is byte-identical
to the npm package template (protected by a skill-drift gate) and carries no SPDX
headers; it is third-party content and excluded from the check.
"""

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
SUFFIXES = {".md", ".yaml", ".yml", ".toml", ".py", ".mjs", ".txt"}
LICENSE_TAG = "SPDX-License-Identifier:"
COPYRIGHT_TAG = "SPDX-FileCopyrightText:"


def commentable_files(root: Path) -> list[str]:
    """Return the git-tracked files whose format supports comments.

    Args:
        root (Path): Repository root directory in which to run `git ls-files`.

    Returns:
        list[str]: Repository-relative POSIX paths of tracked files with a comment-capable suffix.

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
        if Path(name).suffix in SUFFIXES and not name.startswith(".agents/")
    ]


def header_errors(text: str) -> list[str]:
    """Return the SPDX header violations of one file's content.

    Args:
        text (str): File content to check for SPDX license and copyright headers.

    Returns:
        list[str]: One error per violation (missing, misordered, or wrongly separated headers).
    """
    lines = text.splitlines()
    license_at = [i for i, line in enumerate(lines) if LICENSE_TAG in line]
    copyright_at = [i for i, line in enumerate(lines) if COPYRIGHT_TAG in line]
    errors = []
    if not license_at:
        errors.append(f"missing {LICENSE_TAG} header")
    if not copyright_at:
        errors.append(f"missing {COPYRIGHT_TAG} header")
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
        for error in header_errors((REPO_ROOT / name).read_text(encoding="utf-8")):
            print(f"ERROR: {name}: {error}")
            failures += 1
    if failures:
        return 1
    print(f"SPDX headers valid in {len(files)} files (both spacings accepted, EG-LAW-11).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
