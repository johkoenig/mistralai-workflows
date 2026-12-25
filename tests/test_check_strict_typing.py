# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_strict_typing.py (EG-COD-20). Synthetic data only."""

import importlib.util
import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_strict_typing as typing_gate


def completed(returncode: int, stdout: str = "") -> subprocess.CompletedProcess[str]:
    """Build a finished process result for scanner mocks.

    Args:
        returncode (int): Exit code the mock scanner reports.
        stdout (str): Output the mock scanner prints.

    Returns:
        subprocess.CompletedProcess[str]: The mocked process result.
    """
    return subprocess.CompletedProcess(["scanner"], returncode, stdout=stdout, stderr="")


class MainTests(unittest.TestCase):
    """The CLI maps scanner results to gate exit codes."""

    def run_main(self, root: Path, returncode: int) -> int:
        """Run main() against a fake repository with a mocked mypy scanner.

        Args:
            root (Path): Fake repository root containing a .github/workflows/tools directory.
            returncode (int): Exit code the mocked mypy reports.

        Returns:
            int: The exit code of main().
        """
        tools = root / ".github" / "workflows" / "tools"
        tools.mkdir(parents=True, exist_ok=True)
        (tools / "example.py").write_text("x = 1\n", encoding="utf-8")
        with (
            patch.object(typing_gate, "REPO_ROOT", root),
            patch.object(subprocess, "run", return_value=completed(returncode, "scanner output")),
            patch.object(importlib.util, "find_spec", return_value=object()),
        ):
            with redirect_stdout(io.StringIO()):
                return typing_gate.main()

    def test_clean_run_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(0, self.run_main(Path(tmp), 0))

    def test_violations_return_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(1, self.run_main(Path(tmp), 1))

    def test_scanner_crash_returns_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(2, self.run_main(Path(tmp), 2))

    def test_missing_scanner_returns_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".github" / "workflows" / "tools").mkdir(parents=True)
            (root / ".github" / "workflows" / "tools" / "example.py").write_text("x = 1\n", encoding="utf-8")
            with (
                patch.object(typing_gate, "REPO_ROOT", root),
                patch.object(subprocess, "run") as run,
                patch.object(importlib.util, "find_spec", return_value=None),
            ):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(2, typing_gate.main())
                run.assert_not_called()

    def test_no_tools_skips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.object(typing_gate, "REPO_ROOT", Path(tmp)),
                patch.object(importlib.util, "find_spec", return_value=object()),
            ):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(0, typing_gate.main())


    def test_tests_directory_is_scanned(self) -> None:
        """The top-level tests directory joins the mypy targets when present."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tools = root / ".github" / "workflows" / "tools"
            tools.mkdir(parents=True)
            (tools / "example.py").write_text("x = 1\n", encoding="utf-8")
            (root / "tests").mkdir()
            (root / "tests" / "test_example.py").write_text("x = 1\n", encoding="utf-8")
            commands: list[list[str]] = []

            def capturing_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
                """Record the scanner command and report success.

                Args:
                    command (list[str]): Scanner command line (recorded).
                    **kwargs (object): Further subprocess.run arguments (unused).

                Returns:
                    subprocess.CompletedProcess[str]: A successful process result.
                """
                commands.append(command)
                return completed(0)

            with (
                patch.object(typing_gate, "REPO_ROOT", root),
                patch.object(subprocess, "run", side_effect=capturing_run),
                patch.object(importlib.util, "find_spec", return_value=object()),
            ):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(0, typing_gate.main())
            self.assertEqual(1, len(commands))
            self.assertIn(".github/workflows/tools", commands[0])
            self.assertIn("tests", commands[0])


if __name__ == "__main__":
    unittest.main()
