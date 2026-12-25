# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Validate that a branch name follows the AGENTS.md naming convention."""

from __future__ import annotations

import os
import re
import sys

# Prefixes AGENTS.md allows besides the author's initials. `vibe` is the
# platform-mandated form for Vibe sessions, `dependabot` nests an ecosystem
# segment, and release automation uses `release`/`maint`/`hotfix`.
KNOWN_PREFIXES = frozenset(
    {"fix", "feature", "release", "maint", "dependabot", "vibe", "hotfix"}
)
# EG-DEV-21 forbids these prefixes outright; the value names the replacement
# the error message points to. `feat` is not in KNOWN_PREFIXES either, so the
# forbidden check below produces the precise message.
FORBIDDEN_PREFIXES = {"feat": "feature", "bugfix": "fix"}
# Author initials: 2-4 lowercase letters (AGENTS.md: "the author's initials").
INITIALS_RE = re.compile(r"^[a-z]{2,4}$")
# Lowercase kebab-case segment.
KEBAB_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# Release/maint/hotfix automation and Dependabot descriptions also carry dots
# (release/v1.2.3, dependabot/uv/uv-build-gte-0.14.0-and-lt-0.15.0).
DOTTED_RE = re.compile(r"^[a-z0-9]+([.-][a-z0-9]+)*$")
# Dependabot ecosystem segment (github_actions, npm_and_yarn, ...).
ECOSYSTEM_RE = re.compile(r"^[a-z0-9_]+$")
# Protected base branches are never validated as work branches.
EXEMPT_BRANCHES = frozenset({"main"})


def validate_branch(name: str) -> list[str]:
    """Return all convention violations of a branch name; empty when valid.

    Args:
        name: Branch name to validate (for example the pull request head ref).

    Returns:
        Human-readable violations; empty when the name satisfies AGENTS.md.
    """
    if name in EXEMPT_BRANCHES:
        return []
    segments = name.split("/")
    if any(not segment for segment in segments):
        return [f"empty segment in {name!r}"]
    prefix = segments[0]
    if prefix in FORBIDDEN_PREFIXES:
        replacement = FORBIDDEN_PREFIXES[prefix]
        return [
            f"prefix {prefix!r} is forbidden (EG-DEV-21): use {replacement!r} instead"
        ]
    if prefix not in KNOWN_PREFIXES and not INITIALS_RE.match(prefix):
        allowed = ", ".join(sorted(KNOWN_PREFIXES))
        return [
            f"unknown prefix {prefix!r}: expected one of {allowed} or the author's initials"
        ]
    if prefix == "dependabot":
        if len(segments) != 3:
            return [
                "dependabot branches nest an ecosystem segment: dependabot/<ecosystem>/<description>"
            ]
        errors = []
        if not ECOSYSTEM_RE.match(segments[1]):
            errors.append(
                f"ecosystem segment {segments[1]!r} is not lowercase "
                "(underscores allowed)"
            )
        if not DOTTED_RE.match(segments[2]):
            errors.append(
                f"description segment {segments[2]!r} is not lowercase "
                "kebab-case (dots allowed)"
            )
        return errors
    if prefix == "vibe":
        if len(segments) != 2 or not KEBAB_RE.match(segments[1]):
            return [
                "vibe branches use the platform form vibe/<slug>-<suffix> in lowercase kebab-case"
            ]
        return []
    if len(segments) != 2:
        return [
            f"{prefix} branches carry exactly one description segment: {prefix}/<description>"
        ]
    pattern = DOTTED_RE if prefix in {"release", "maint", "hotfix"} else KEBAB_RE
    if not pattern.match(segments[1]):
        return [f"description segment {segments[1]!r} is not lowercase kebab-case"]
    return []


def main() -> int:
    """Validate BRANCH_NAME; skip when the event carries no head ref.

    Returns:
        0 when the name is valid or there is nothing to validate, 1 on
        violations.
    """
    name = os.environ.get("BRANCH_NAME", "").strip()
    if not name:
        print("no branch name in this event; nothing to validate")
        return 0
    errors = validate_branch(name)
    for error in errors:
        print(f"branch name violation: {error}")
    if errors:
        print(f"branch {name!r} violates the AGENTS.md naming convention")
        return 1
    print(f"branch {name!r} satisfies the AGENTS.md naming convention")
    return 0


if __name__ == "__main__":
    sys.exit(main())
