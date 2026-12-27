# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Verify that THIRD-PARTY-LICENSES.md lists every declared dependency (EG-LAW-21).

Every dependency declared in a git-tracked requirements file must appear in
THIRD-PARTY-LICENSES.md with its license and provenance. Package names are
matched with word boundaries so that `mdformat` does not match `mdformat-gfm`.
When no requirements file exists (for example in a fresh template project),
the check skips.

Repository adaptation (issue #335): the check additionally validates lockfile
coverage for the uv/bun ecosystem, which has no requirements*.txt files. Every
third-party package of a git-tracked `uv.lock` and `bun.lock` must be named in
THIRD-PARTY-LICENSES.md, either directly or through a documented wildcard
group. The wildcard groups are machine-read from the `wildcard:` lines of the
coverage-rules block in THIRD-PARTY-LICENSES.md (single source of truth).
Fenced code blocks are excluded from the word-boundary haystack of the
lockfile matching so that the machine-readable patterns cannot accidentally
satisfy a package name. Local first-party packages are excluded mechanically:
uv workspace members carry a non-registry source (`virtual`/`editable`) in
`uv.lock`, and the bun workspace root is not a registry package in `bun.lock`.
The adopted requirements-file matching above is unchanged.

Usage:
    python3 .github/workflows/tools/check_third_party_licenses.py
"""

import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
LICENSES_FILE = "THIRD-PARTY-LICENSES.md"
LOCKFILES = ("uv.lock", "bun.lock")
WILDCARD_PREFIX = "wildcard:"
# uv sources that mark a local first-party workspace member instead of a third-party package.
LOCAL_UV_SOURCES = ("virtual", "editable")


def declared_dependencies(text: str) -> list[str]:
    """Return the package names declared in a requirements file's content.

    Args:
        text (str): Content of a requirements file.

    Returns:
        list[str]: Package names without version specifiers, extras, or comments.
    """
    names = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name = re.split(r"[<>=!~\[]", stripped, maxsplit=1)[0].strip()
        if name:
            names.append(name)
    return names


def license_errors(dependencies: list[str], licenses_text: str) -> list[str]:
    """Return errors for dependencies missing from the licenses document.

    Args:
        dependencies (list[str]): Package names declared in the requirements files.
        licenses_text (str): Content of THIRD-PARTY-LICENSES.md.

    Returns:
        list[str]: One error per dependency not listed in the licenses document.
    """
    errors = []
    haystack = licenses_text.lower()
    for name in dependencies:
        pattern = re.compile(r"(?<![-\w])" + re.escape(name.lower()) + r"(?![-\w])")
        if not pattern.search(haystack):
            errors.append(f"dependency '{name}' is not listed in {LICENSES_FILE} (EG-LAW-21)")
    return errors


def prose_haystack(licenses_text: str) -> str:
    """Return the licenses document prose without fenced code blocks, lowercased.

    Fenced blocks carry the machine-readable coverage rules; they must not
    satisfy word-boundary name matches (repository adaptation, issue #335).

    Args:
        licenses_text (str): Content of THIRD-PARTY-LICENSES.md.

    Returns:
        str: Lowercased text with fenced code blocks removed.
    """
    lines = []
    in_fence = False
    for line in licenses_text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            lines.append(line)
    return "\n".join(lines).lower()


def wildcard_patterns(licenses_text: str) -> list[str]:
    """Return the documented wildcard group patterns of the licenses document.

    Args:
        licenses_text (str): Content of THIRD-PARTY-LICENSES.md.

    Returns:
        list[str]: fnmatch patterns from the lines starting with `wildcard:`.
    """
    patterns = []
    for line in licenses_text.splitlines():
        stripped = line.strip()
        if stripped.startswith(WILDCARD_PREFIX):
            pattern = stripped[len(WILDCARD_PREFIX) :].strip()
            if pattern:
                patterns.append(pattern)
    return patterns


def is_listed(name: str, haystack: str, patterns: list[str]) -> bool:
    """Return whether a package name is covered by the licenses document.

    Args:
        name (str): Package name to look up.
        haystack (str): Lowercased prose of the licenses document (no fences).
        patterns (list[str]): Documented wildcard group patterns.

    Returns:
        bool: True when the name appears with word boundaries in the prose or
            matches a documented wildcard pattern (case-insensitive).
    """
    if re.search(r"(?<![-\w])" + re.escape(name.lower()) + r"(?![-\w])", haystack):
        return True
    lowered = name.lower()
    return any(fnmatch.fnmatchcase(lowered, pattern.lower()) for pattern in patterns)


def lockfile_errors(names: list[str], licenses_text: str, origin: str) -> list[str]:
    """Return errors for lockfile packages missing from the licenses document.

    Args:
        names (list[str]): Third-party package names from a lockfile.
        licenses_text (str): Content of THIRD-PARTY-LICENSES.md.
        origin (str): Lockfile name, used in the error messages.

    Returns:
        list[str]: One error per package not listed in the licenses document.
    """
    haystack = prose_haystack(licenses_text)
    patterns = wildcard_patterns(licenses_text)
    errors = []
    for name in names:
        if not is_listed(name, haystack, patterns):
            errors.append(f"package '{name}' from {origin} is not listed in {LICENSES_FILE} (EG-LAW-21)")
    return errors


def uv_lock_dependencies(text: str) -> list[str]:
    """Return the third-party package names of a uv.lock content.

    Local first-party workspace members (source `virtual` or `editable`) are
    excluded; every other source (registry, git, url, ...) is third-party and
    must be listed (repository adaptation, issue #335).

    Args:
        text (str): Content of uv.lock.

    Returns:
        list[str]: Package names with a third-party source.
    """
    names = []
    for block in re.split(r"^\[\[package\]\]\s*$", text, flags=re.MULTILINE)[1:]:
        name_match = re.search(r'^name = "([^"]+)"', block, re.MULTILINE)
        source_match = re.search(r"^source = \{ ([^}]*) \}", block, re.MULTILINE)
        if not name_match:
            continue
        source = source_match.group(1) if source_match else ""
        if any(kind in source for kind in LOCAL_UV_SOURCES):
            continue
        names.append(name_match.group(1))
    return names


def bun_lock_dependencies(text: str) -> list[str]:
    """Return the third-party package names of a bun.lock content.

    The name is taken from the resolved spec (first array element,
    `name@version`) of every entry of the `packages` map, so disambiguated
    keys such as `@types/node/undici-types` resolve to the real package name.
    bun.lock is JSONC: trailing commas are stripped before parsing.

    Args:
        text (str): Content of bun.lock.

    Returns:
        list[str]: Sorted distinct package names of the locked packages.

    Raises:
        ValueError: When the lockfile is not parseable JSON.
    """
    stripped = re.sub(r",(\s*[}\]])", r"\1", text)
    try:
        data: dict[str, Any] = json.loads(stripped)
    except json.JSONDecodeError as error:
        raise ValueError(f"unparseable bun.lock JSON: {error}") from error
    packages = data.get("packages")
    if not isinstance(packages, dict):
        return []
    names = []
    for entry in packages.values():
        if not isinstance(entry, list) or not entry:
            continue
        spec = entry[0]
        if not isinstance(spec, str):
            continue
        at = spec.rfind("@")
        names.append(spec[:at] if at > 0 else spec)
    return sorted(set(names))


def main() -> int:
    """Check that every declared and locked dependency is listed in THIRD-PARTY-LICENSES.md.

    Returns:
        int: 0 when all dependencies are listed or no manifest exists, 1 on missing entries, 2 on git failure.
    """
    result = subprocess.run(
        ["git", "ls-files", "*requirements*.txt", *LOCKFILES], capture_output=True, text=True, cwd=REPO_ROOT
    )
    if result.returncode != 0:
        print(f"ERROR: git failed: {result.stderr.strip()}")
        return 2
    files = result.stdout.split()
    if not files:
        print("SKIP: no requirements files or lockfiles found (EG-LAW-21).")
        return 0
    licenses_path = REPO_ROOT / LICENSES_FILE
    if not licenses_path.is_file():
        print(f"ERROR: {LICENSES_FILE} is missing but dependency manifests exist (EG-LAW-21)")
        return 1
    licenses_text = licenses_path.read_text(encoding="utf-8")
    failures = 0
    for name in files:
        text = (REPO_ROOT / name).read_text(encoding="utf-8")
        if name == "uv.lock":
            errors = lockfile_errors(uv_lock_dependencies(text), licenses_text, name)
        elif name == "bun.lock":
            try:
                names = bun_lock_dependencies(text)
            except ValueError as parse_error:
                print(f"ERROR: cannot parse {name}: {parse_error} (EG-LAW-21)")
                failures += 1
                continue
            errors = lockfile_errors(names, licenses_text, name)
        else:
            errors = license_errors(declared_dependencies(text), licenses_text)
        for error in errors:
            print(f"ERROR: {error}")
            failures += 1
    if failures:
        return 1
    print(f"All declared and locked dependencies are listed in {LICENSES_FILE} (EG-LAW-21).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
