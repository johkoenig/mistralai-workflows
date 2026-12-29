# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors
"""Tests for tools/audit_gate.py (repository-owned dependency audit gate)."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import audit_gate


def make_entry(
    advisory_id: str = "GHSA-test-1234",
    package: str = "example",
    issue: int = 1,
) -> dict[str, Any]:
    """Builds a valid known-unfixed entry dict.

    Args:
        advisory_id (str): The OSV advisory id.
        package (str): The package name.
        issue (int): The tracking issue number.

    Returns:
        dict[str, Any]: A valid entry with all required fields.
    """
    return {
        "id": advisory_id,
        "package": package,
        "issue": issue,
        "reason": "No fix available upstream.",
        "added": "2026-12-23",
        "review_by": "2027-01-23",
    }


def make_advisory(
    advisory_id: str = "GHSA-test-1234",
    package: str = "example",
    version: str = "1.0.0",
    fix_versions: list[str] | None = None,
    aliases: list[str] | None = None,
) -> dict[str, Any]:
    """Builds a normalized advisory dict as produced by the audit runners.

    Args:
        advisory_id (str): The OSV advisory id.
        package (str): The package name.
        version (str): The installed version.
        fix_versions (list[str] | None): Available fix versions (empty = no fix).
        aliases (list[str] | None): Alternative advisory ids.

    Returns:
        dict[str, Any]: A normalized advisory dict.
    """
    return {
        "id": advisory_id,
        "aliases": aliases or [],
        "package": package,
        "version": version,
        "fix_versions": fix_versions or [],
    }


class LoadKnownAdvisoriesTests(unittest.TestCase):
    """The JSON list loader validates structure and required fields."""

    def test_valid_json(self) -> None:
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "known-unfixed.json"
            entries = [make_entry()]
            path.write_text(json.dumps({"entries": entries}), encoding="utf-8")
            result = audit_gate.load_known_advisories(path)
            self.assertEqual(entries, result)

    def test_missing_file_returns_empty(self) -> None:
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "known-unfixed.json"
            result = audit_gate.load_known_advisories(path)
            self.assertEqual([], result)

    def test_malformed_json_raises(self) -> None:
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "known-unfixed.json"
            path.write_text("{ not valid json", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                audit_gate.load_known_advisories(path)

    def test_invalid_top_level_structure_raises(self) -> None:
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "known-unfixed.json"
            path.write_text(json.dumps({"advisories": []}), encoding="utf-8")
            with self.assertRaises(SystemExit):
                audit_gate.load_known_advisories(path)

    def test_missing_required_field_raises(self) -> None:
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "known-unfixed.json"
            entry = make_entry()
            del entry["issue"]
            path.write_text(json.dumps({"entries": [entry]}), encoding="utf-8")
            with self.assertRaises(SystemExit):
                audit_gate.load_known_advisories(path)

    def test_non_mapping_entry_raises(self) -> None:
        with TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "known-unfixed.json"
            path.write_text(json.dumps({"entries": ["not-a-dict"]}), encoding="utf-8")
            with self.assertRaises(SystemExit):
                audit_gate.load_known_advisories(path)


class ClassifyTests(unittest.TestCase):
    """Advisory classification preserves fail and warn semantics."""

    def test_unlisted_advisory_without_fix_fails(self) -> None:
        advisories = [make_advisory(fix_versions=[])]
        fails, warns = audit_gate.classify(advisories, [])
        self.assertEqual(1, len(fails))
        self.assertEqual(0, len(warns))
        self.assertIn("not listed", fails[0])

    def test_listed_advisory_without_fix_warns(self) -> None:
        entry = make_entry()
        advisories = [make_advisory(fix_versions=[])]
        fails, warns = audit_gate.classify(advisories, [entry])
        self.assertEqual(0, len(fails))
        self.assertEqual(1, len(warns))
        self.assertIn("known-unfixed", warns[0])

    def test_listed_advisory_with_fix_fails(self) -> None:
        entry = make_entry()
        advisories = [make_advisory(fix_versions=["1.0.1"])]
        fails, warns = audit_gate.classify(advisories, [entry])
        self.assertEqual(1, len(fails))
        self.assertEqual(0, len(warns))
        self.assertIn("fix available", fails[0])
        self.assertIn("stale", fails[0])

    def test_unlisted_advisory_with_fix_fails(self) -> None:
        advisories = [make_advisory(fix_versions=["1.0.1"])]
        fails, warns = audit_gate.classify(advisories, [])
        self.assertEqual(1, len(fails))
        self.assertEqual(0, len(warns))
        self.assertIn("fix available", fails[0])

    def test_alias_matching(self) -> None:
        entry = make_entry(advisory_id="GHSA-primary")
        entry["aliases"] = ["CVE-2026-0001"]
        advisories = [
            make_advisory(
                advisory_id="CVE-2026-0001",
                fix_versions=[],
            )
        ]
        fails, warns = audit_gate.classify(advisories, [entry])
        self.assertEqual(0, len(fails))
        self.assertEqual(1, len(warns))

    def test_case_insensitive_package_and_id(self) -> None:
        entry = make_entry(advisory_id="GHSA-ABC-1234", package="Pillow")
        advisories = [
            make_advisory(
                advisory_id="ghsa-abc-1234",
                package="pillow",
                fix_versions=[],
            )
        ]
        fails, warns = audit_gate.classify(advisories, [entry])
        self.assertEqual(0, len(fails))
        self.assertEqual(1, len(warns))


if __name__ == "__main__":
    unittest.main()
