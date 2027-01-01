# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_dependency_audit.py (EG-SEC-32)."""

import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_dependency_audit as audit


def sample_audit(vulns: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a pip-audit JSON document with one dependency carrying vulns.

    Args:
        vulns (list[dict[str, Any]]): Vulnerability entries of the example dependency.

    Returns:
        dict[str, Any]: pip-audit JSON document with a single dependency.
    """
    return {"dependencies": [{"name": "example", "version": "1.0.0", "vulns": vulns}], "fixes": []}


class CollectVulnerabilitiesTests(unittest.TestCase):
    """pip-audit JSON is flattened into vulnerability records."""

    def test_flattening(self) -> None:
        data = sample_audit([{"id": "GHSA-1", "fix_versions": ["1.0.1"]}])
        records = audit.collect_vulnerabilities(data)
        self.assertEqual(1, len(records))
        self.assertEqual("example", records[0]["package"])
        self.assertEqual("GHSA-1", records[0]["id"])
        self.assertEqual(["1.0.1"], records[0]["fix_versions"])

    def test_clean_audit_yields_no_records(self) -> None:
        self.assertEqual([], audit.collect_vulnerabilities(sample_audit([])))


class AuditErrorsTests(unittest.TestCase):
    """Findings are evaluated against the known-unfixed allowlist."""

    def test_unhandled_vulnerability_fails(self) -> None:
        vulns = [{"package": "example", "version": "1.0.0", "id": "GHSA-1", "fix_versions": ["1.0.1"]}]
        errors = audit.audit_errors(vulns, [])
        self.assertTrue(any("unhandled vulnerability" in error for error in errors))

    def test_allowlisted_without_fix_passes(self) -> None:
        vulns = [{"package": "example", "version": "1.0.0", "id": "GHSA-1", "fix_versions": []}]
        allowlist = [{"id": "GHSA-1", "package": "example", "issue": "#9", "reason": "no fix yet"}]
        self.assertEqual([], audit.audit_errors(vulns, allowlist))

    def test_allowlisted_with_fix_available_fails(self) -> None:
        """The gate re-evaluates fix availability: a shipped fix must be adopted."""
        vulns = [{"package": "example", "version": "1.0.0", "id": "GHSA-1", "fix_versions": ["1.0.1"]}]
        allowlist = [{"id": "GHSA-1", "package": "example", "issue": "#9", "reason": "no fix yet"}]
        errors = audit.audit_errors(vulns, allowlist)
        self.assertTrue(any("fix available" in error and "#9" in error for error in errors))

    def test_allowlist_entry_for_other_package_does_not_match(self) -> None:
        vulns = [{"package": "example", "version": "1.0.0", "id": "GHSA-1", "fix_versions": []}]
        allowlist = [{"id": "GHSA-1", "package": "other", "issue": "#9"}]
        errors = audit.audit_errors(vulns, allowlist)
        self.assertTrue(any("unhandled vulnerability" in error for error in errors))


class LoadAllowlistTests(unittest.TestCase):
    """The known-unfixed list is loaded from the repository root."""

    def test_missing_file_means_empty_list(self) -> None:
        with TemporaryDirectory() as directory:
            self.assertEqual([], audit.load_allowlist(Path(directory)))

    def test_entries_are_loaded(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / audit.ALLOWLIST_FILE
            path.write_text(json.dumps({"entries": [{"id": "GHSA-1", "package": "x", "issue": "#1"}]}), encoding="utf-8")
            entries = audit.load_allowlist(Path(directory))
            self.assertEqual(1, len(entries))
            self.assertEqual("GHSA-1", entries[0]["id"])

    def test_invalid_structure_fails(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / audit.ALLOWLIST_FILE
            path.write_text('{"no_entries": true}', encoding="utf-8")
            with self.assertRaises(ValueError):
                audit.load_allowlist(Path(directory))


class MainTests(unittest.TestCase):
    """The CLI runs the scanner and evaluates the findings."""

    def run_main(self, stdout: str, returncode: int, files: list[str], root: Path) -> tuple[int, str]:
        """Run audit.main() with a faked subprocess.run.

        Args:
            stdout (str): stdout the fake audit scanner returns.
            returncode (int): Exit code the fake audit scanner returns.
            files (list[str]): Requirements files the fake git ls-files returns.
            root (Path): Repository root patched into the module under test.

        Returns:
            tuple[int, str]: Exit code and captured stdout of the run.
        """
        def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            if command[1:3] == ["ls-files", "*requirements*.txt"] or "ls-files" in command:
                return subprocess.CompletedProcess(command, 0, "\n".join(files), "")
            return subprocess.CompletedProcess(command, returncode, stdout, "")

        output = io.StringIO()
        with (
            patch("subprocess.run", side_effect=fake_run),
            patch.object(audit, "REPO_ROOT", root),
            redirect_stdout(output),
        ):
            code = audit.main()
        return code, output.getvalue()

    def test_no_requirements_files_skips(self) -> None:
        with TemporaryDirectory() as directory:
            code, out = self.run_main("", 0, [], Path(directory))
            self.assertEqual(0, code)
            self.assertIn("SKIP", out)

    def test_clean_audit_passes(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "requirements-ci.txt").write_text("example==1.0.0\n", encoding="utf-8")
            code, out = self.run_main(json.dumps(sample_audit([])), 0, ["requirements-ci.txt"], root)
            self.assertEqual(0, code)
            self.assertIn("clean", out)

    def test_vulnerability_fails(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "requirements-ci.txt").write_text("example==1.0.0\n", encoding="utf-8")
            payload = json.dumps(sample_audit([{"id": "GHSA-1", "fix_versions": ["1.0.1"]}]))
            code, out = self.run_main(payload, 1, ["requirements-ci.txt"], root)
            self.assertEqual(1, code)
            self.assertIn("unhandled vulnerability", out)

    def test_scanner_failure_fails_closed(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "requirements-ci.txt").write_text("example==1.0.0\n", encoding="utf-8")
            code, _ = self.run_main("", 2, ["requirements-ci.txt"], root)
            self.assertEqual(2, code)

    def test_malformed_scanner_output_fails_closed(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "requirements-ci.txt").write_text("example==1.0.0\n", encoding="utf-8")
            code, _ = self.run_main("not json", 0, ["requirements-ci.txt"], root)
            self.assertEqual(2, code)


class RepositoryTests(unittest.TestCase):
    """The real audit runs as its own CI gate, not in the unit suite.

    The dedicated dependency-audit CI job installs the pinned toolchain
    (including pip-audit) and runs .github/workflows/tools/check_dependency_audit.py against
    the real manifest. The unit suite stays deterministic and
    network-independent: a live scanner run here would depend on the
    runner having pip-audit installed and on OSV API availability.
    """

    def test_real_audit_runs_as_dedicated_ci_gate(self) -> None:
        """Document that the live audit is covered by the dependency-audit job."""
        # Repo adaptation (owner decision 2026-12-25, issue #276): this repo runs its
        # audits through tools/audit_gate.py (uv audit + bun audit) in the eg-pipeline.yml
        # dependencies job instead of the EG pip-audit/requirements-ci.txt wiring.
        workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "eg-pipeline.yml").read_text(encoding="utf-8")
        self.assertIn("tools/audit_gate.py", workflow)


if __name__ == "__main__":
    unittest.main()
