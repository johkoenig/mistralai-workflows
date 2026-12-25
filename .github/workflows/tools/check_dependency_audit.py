# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors
"""Audit declared dependencies for known vulnerabilities (EG-SEC-32).

Runs pip-audit (pinned in requirements-ci.txt) over every git-tracked
requirements file and evaluates the findings against the known-unfixed list
at the repository root (known-unfixed.json):

- A vulnerability with an available fix must be fixed by bumping the pin
  (the dependency updater handles this per EG-SEC-31).
- A vulnerability without an available fix may be carried on the
  known-unfixed list, whose entries reference their security-labeled issue.
- An allowlisted vulnerability that now has a fix available is reported:
  the pin must be bumped, the list entry removed, and the issue closed.

The gate re-evaluates fix availability on every run. Scanner or
infrastructure failures fail closed (exit 2). When no requirements file
exists (for example in a fresh template project), the check skips.

Usage:
    python3 .github/workflows/tools/check_dependency_audit.py
"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root
ALLOWLIST_FILE = "known-unfixed.json"


def load_allowlist(root: Path) -> list[dict[str, Any]]:
    """Return the known-unfixed entries; a missing file means an empty list.

    Args:
        root (Path): Repository root containing known-unfixed.json.

    Returns:
        list[dict[str, Any]]: Allowlist entries from the 'entries' list of the file.

    Raises:
        ValueError: When the file exists but does not contain an 'entries' list.
    """
    path = root / ALLOWLIST_FILE
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ValueError(f"{ALLOWLIST_FILE} must contain an 'entries' list")
    return [entry for entry in entries if isinstance(entry, dict)]


def collect_vulnerabilities(audit: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten pip-audit JSON output into vulnerability records.

    Args:
        audit (dict[str, Any]): Parsed pip-audit JSON document.

    Returns:
        list[dict[str, Any]]: One record per vulnerability with package, version, id, and fix_versions keys.
    """
    records = []
    for dependency in audit.get("dependencies", []):
        for vuln in dependency.get("vulns", []):
            records.append(
                {
                    "package": dependency.get("name", "?"),
                    "version": dependency.get("version", "?"),
                    "id": vuln.get("id", "?"),
                    "fix_versions": vuln.get("fix_versions") or [],
                }
            )
    return records


def audit_errors(vulnerabilities: list[dict[str, Any]], allowlist: list[dict[str, Any]]) -> list[str]:
    """Return EG-SEC-32 errors for the found vulnerabilities.

    Args:
        vulnerabilities (list[dict[str, Any]]): Vulnerability records from collect_vulnerabilities.
        allowlist (list[dict[str, Any]]): Known-unfixed entries from load_allowlist.

    Returns:
        list[str]: One error per unhandled vulnerability or allowlisted vulnerability with a fix available.
    """
    errors = []
    for vuln in vulnerabilities:
        entry = next(
            (
                item
                for item in allowlist
                if item.get("id") == vuln["id"] and item.get("package", vuln["package"]) == vuln["package"]
            ),
            None,
        )
        if entry is None:
            fixes = ", ".join(vuln["fix_versions"]) or "none"
            errors.append(
                f"unhandled vulnerability {vuln['id']} in {vuln['package']} {vuln['version']} "
                f"(fix versions: {fixes}); bump the pin or add a known-unfixed entry "
                f"with a security-labeled issue to {ALLOWLIST_FILE} (EG-SEC-32)"
            )
        elif vuln["fix_versions"]:
            errors.append(
                f"fix available for allowlisted {vuln['id']} in {vuln['package']}: "
                f"bump the pin, remove the {ALLOWLIST_FILE} entry, and close {entry.get('issue', 'the issue')} (EG-SEC-32)"
            )
    return errors


def main() -> int:
    """Run the dependency audit and evaluate findings against the allowlist.

    Returns:
        int: 0 when the audit is clean or skipped, 1 on findings, 2 on scanner or evaluation failure.
    """
    result = subprocess.run(
        ["git", "ls-files", "*requirements*.txt"], capture_output=True, text=True, cwd=REPO_ROOT
    )
    if result.returncode != 0:
        print(f"ERROR: git failed: {result.stderr.strip()}")
        return 2
    files = result.stdout.split()
    if not files:
        print("SKIP: no requirements files found (EG-SEC-32).")
        return 0
    command = [sys.executable, "-m", "pip_audit", "-f", "json"]
    for name in files:
        command.extend(["-r", name])
    try:
        audit = subprocess.run(command, capture_output=True, text=True, cwd=REPO_ROOT, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as scan_error:
        print(f"ERROR: dependency audit scanner failed: {type(scan_error).__name__} (EG-SEC-32)")
        return 2
    if audit.returncode not in (0, 1):
        print(f"ERROR: dependency audit scanner failed (exit {audit.returncode}): {audit.stderr.strip()[:200]}")
        return 2
    try:
        findings = collect_vulnerabilities(json.loads(audit.stdout))
        allowlist = load_allowlist(REPO_ROOT)
    except (json.JSONDecodeError, ValueError) as eval_error:
        print(f"ERROR: cannot evaluate audit output: {eval_error}")
        return 2
    errors = audit_errors(findings, allowlist)
    for error in errors:
        print(f"ERROR: {error}")
    if errors:
        return 1
    print(f"Dependency audit clean: {len(findings)} vulnerabilities, {len(allowlist)} allowlisted (EG-SEC-32).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
