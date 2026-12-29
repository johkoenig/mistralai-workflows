# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""CI gate for the dependency audits with a known-unfixed list.

Runs ``uv audit --frozen --output-format json`` (Python lock) and ``bun audit --json``
(JS/TS lock), then classifies every reported advisory against the committed list
``known-unfixed.json`` (repo root). Semantics, re-evaluated on every run:

- advisory WITH an available fix version -> FAIL (exit 1), even when listed;
- advisory without a fix, NOT listed     -> FAIL (exit 1);
- advisory without a fix, listed         -> WARN (printed, exit stays 0).

So the gate goes red again the moment upstream ships a fix, until the lock is bumped
and the entry removed. A missing list file counts as an empty list (every unfixed
advisory fails).

Every entry MUST reference an open issue labeled `security` (field `issue`) that
tracks "bump the lock as soon as a fix exists". When upstream ships a fix: bump the
lock, remove the entry here, close the referenced issue.

Entry fields: id (OSV id; CVE/GHSA aliases from the audit output match too), package,
issue (GitHub issue number), reason, added (YYYY-MM-DD), review_by (YYYY-MM-DD).
The list uses a top-level ``entries`` list as named by EG-SEC-32.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
KNOWN_FILE = REPO_ROOT / "known-unfixed.json"

# Advisory fields that carry fix information in the audit JSON outputs.
_FIX_FIELDS = ("fix_versions", "patched_versions", "fixAvailable", "fix_available")


def load_known_advisories(path: Path) -> list[dict[str, Any]]:
    """Loads and validates the known-unfixed list; a missing file counts as empty.

    Args:
        path (Path): Path of the JSON list file.

    Returns:
        list[dict[str, Any]]: The list of entry dicts (each with id, package, issue,
        ...).

    Raises:
        SystemExit: When the file exists but is malformed.
    """
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise SystemExit(f"{path.name} must be a mapping with an 'entries' list")
    entries: list[dict[str, Any]] = []
    for entry in data["entries"]:
        if not isinstance(entry, dict):
            raise SystemExit(f"{path.name}: every entry must be a mapping")
        missing = [
            key
            for key in ("id", "package", "issue", "added", "review_by")
            if key not in entry
        ]
        if missing:
            raise SystemExit(f"{path.name}: entry missing field(s) {missing}: {entry}")
        entries.append(entry)
    return entries


def _fix_versions(advisory: dict[str, Any]) -> list[str]:
    """Extracts the fix versions of one advisory from whatever fix field it carries.

    Args:
        advisory (dict[str, Any]): One normalized advisory dict.

    Returns:
        list[str]: The list of fix versions (empty when no fix is available).
    """
    for field in _FIX_FIELDS:
        value = advisory.get(field)
        if isinstance(value, list) and value:
            return [str(item) for item in value]
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        if value is True:
            return ["(fix available)"]
    return []


def run_uv_audit() -> list[dict[str, Any]]:
    """Runs the Python lock audit and normalizes the result to advisory dicts.

    Returns:
        list[dict[str, Any]]: List of dicts with keys id, aliases, package, version,
        fix_versions.

    Raises:
        SystemExit: When the audit command itself fails.
    """
    command = [
        "uv",
        "audit",
        "--frozen",
        "--output-format",
        "json",
        "--preview-features",
        "audit",
    ]
    result = subprocess.run(
        command, cwd=REPO_ROOT, capture_output=True, text=True, check=False
    )
    if result.returncode not in (0, 1):
        raise SystemExit(f"uv audit failed to run: {result.stderr.strip()}")
    payload = json.loads(result.stdout or "{}")
    normalized: list[dict[str, Any]] = []
    for vuln in payload.get("vulnerabilities", []):
        dependency = vuln.get("dependency", {})
        normalized.append(
            {
                "id": str(vuln.get("id") or vuln.get("display_id") or ""),
                "aliases": [str(alias) for alias in vuln.get("aliases", [])],
                "package": str(dependency.get("name", "")),
                "version": str(dependency.get("version", "")),
                "fix_versions": _fix_versions(vuln),
            }
        )
    return normalized


def run_bun_audit() -> list[dict[str, Any]]:
    """Runs the JS/TS lock audit and normalizes the result to advisory dicts.

    Returns:
        list[dict[str, Any]]: List of dicts with keys id, aliases, package, version,
        fix_versions.

    Raises:
        SystemExit: When the audit command itself fails.
    """
    result = subprocess.run(
        ["bun", "audit", "--json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in (0, 1):
        raise SystemExit(f"bun audit failed to run: {result.stderr.strip()}")
    payload = json.loads(result.stdout or "{}")
    normalized: list[dict[str, Any]] = []
    vulnerabilities = payload.get("vulnerabilities")
    if not isinstance(vulnerabilities, dict):
        return normalized
    for package, info in vulnerabilities.items():
        if not isinstance(info, dict):
            continue
        for advisory in info.get("vulnerabilities", []):
            if not isinstance(advisory, dict):
                continue
            normalized.append(
                {
                    "id": str(advisory.get("id", "")),
                    "aliases": [str(alias) for alias in advisory.get("aliases", [])],
                    "package": str(package),
                    "version": str(info.get("version", advisory.get("version", ""))),
                    "fix_versions": _fix_versions(advisory),
                }
            )
    return normalized


def classify(
    advisories: list[dict[str, Any]], known: list[dict[str, Any]]
) -> tuple[list[str], list[str]]:
    """Classifies advisories into FAIL and WARN verdict lines.

    Args:
        advisories (list[dict[str, Any]]): Normalized advisory dicts from the audit
            runs.
        known (list[dict[str, Any]]): Entries of the known-unfixed list.

    Returns:
        tuple[list[str], list[str]]: Tuple (fail_lines, warn_lines).
    """
    known_keys = {
        (str(entry["package"]).lower(), str(entry["id"]).upper()): entry
        for entry in known
    }
    for entry in known:
        for alias in entry.get("aliases", []) or []:
            known_keys[(str(entry["package"]).lower(), str(alias).upper())] = entry
    fails: list[str] = []
    warns: list[str] = []
    for advisory in advisories:
        ids = [advisory["id"], *advisory["aliases"]]
        known_entry: dict[str, Any] | None = None
        for advisory_id in ids:
            key = (advisory["package"].lower(), advisory_id.upper())
            if key in known_keys:
                known_entry = known_keys[key]
                break
        label = f"{advisory['id']} ({advisory['package']} {advisory['version']})"
        if advisory["fix_versions"]:
            fails.append(
                f"FAIL {label}: fix available {advisory['fix_versions']}"
                + (
                    ""
                    if known_entry is None
                    else f" (listed as known-unfixed #{known_entry['issue']}, list entry is stale)"
                )
            )
        elif known_entry is not None:
            warns.append(
                f"WARN {label}: no fix available, listed as known-unfixed "
                f"(issue #{known_entry['issue']}, review_by {known_entry['review_by']})"
            )
        else:
            fails.append(
                f"FAIL {label}: no fix available and not listed in {KNOWN_FILE.name}"
            )
    return fails, warns


def main() -> int:
    """Runs both audits, applies the known-unfixed list and prints the verdict.

    Returns:
        int: Exit code: 1 when any advisory FAILs, 0 otherwise (warnings allowed).
    """
    known = load_known_advisories(KNOWN_FILE)
    advisories = run_uv_audit() + run_bun_audit()
    fails, warns = classify(advisories, known)
    for line in warns:
        print(line)
    for line in fails:
        print(line)
    if not advisories:
        print(
            f"OK no known vulnerabilities in the committed locks ({KNOWN_FILE.name}: {len(known)} known-unfixed entries)"
        )
    elif not fails:
        print(
            f"OK {len(advisories)} advisory(ies), all listed as known-unfixed ({len(warns)} warning(s))"
        )
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
