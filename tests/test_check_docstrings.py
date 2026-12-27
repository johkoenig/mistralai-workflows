# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_docstrings.py (EG-COD-60). Synthetic data only."""

import importlib.util
import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_docstrings as docstring_gate


def completed(returncode: int) -> subprocess.CompletedProcess[str]:
    """Build a finished process result for scanner mocks.

    Args:
        returncode (int): Exit code the mock scanner reports.

    Returns:
        subprocess.CompletedProcess[str]: The mocked process result.
    """
    return subprocess.CompletedProcess(["scanner"], returncode, stdout="scanner output", stderr="")


def fake_run(responses: list[subprocess.CompletedProcess[str]]) -> object:
    """Build a subprocess.run replacement returning the given responses in order.

    Args:
        responses (list[subprocess.CompletedProcess[str]]): Results per scanner call.

    Returns:
        object: A callable compatible with subprocess.run.
    """
    remaining = iter(responses)

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """Return the next mocked scanner result.

        Args:
            command (list[str]): Scanner command line (unused).
            **kwargs (object): Further subprocess.run arguments (unused).

        Returns:
            subprocess.CompletedProcess[str]: The next mocked result.
        """
        return next(remaining)

    return run


class MainTests(unittest.TestCase):
    """The CLI combines both scanners into one gate exit code."""

    def run_main(self, root: Path, responses: list[subprocess.CompletedProcess[str]]) -> int:
        """Run main() against a fake repository with mocked scanners.

        Args:
            root (Path): Fake repository root containing a .github/workflows/tools directory.
            responses (list[subprocess.CompletedProcess[str]]): Scanner results in call order.

        Returns:
            int: The exit code of main().
        """
        tools = root / ".github" / "workflows" / "tools"
        tools.mkdir(parents=True, exist_ok=True)
        (tools / "example.py").write_text("x = 1\n", encoding="utf-8")
        with (
            patch.object(docstring_gate, "REPO_ROOT", root),
            patch.object(subprocess, "run", side_effect=fake_run(responses)),
            patch.object(importlib.util, "find_spec", return_value=object()),
        ):
            with redirect_stdout(io.StringIO()):
                return docstring_gate.main()

    def test_both_clean_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(0, self.run_main(Path(tmp), [completed(0), completed(0)]))

    def test_ruff_violations_return_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(1, self.run_main(Path(tmp), [completed(1), completed(0)]))

    def test_pydoclint_violations_return_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(1, self.run_main(Path(tmp), [completed(0), completed(1)]))

    def test_scanner_crash_returns_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(2, self.run_main(Path(tmp), [completed(0), completed(3)]))

    def test_missing_scanner_returns_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".github" / "workflows" / "tools").mkdir(parents=True)
            (root / ".github" / "workflows" / "tools" / "example.py").write_text("x = 1\n", encoding="utf-8")

            def find_spec(name: str) -> object:
                """Report pydoclint as missing, ruff as present.

                Args:
                    name (str): Module name being probed.

                Returns:
                    object: None for pydoclint, a truthy object otherwise.
                """
                return None if name == "pydoclint" else object()

            with (
                patch.object(docstring_gate, "REPO_ROOT", root),
                patch.object(subprocess, "run") as run,
                patch.object(importlib.util, "find_spec", side_effect=find_spec),
            ):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(2, docstring_gate.main())
                run.assert_not_called()

    def test_no_tools_skips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.object(docstring_gate, "REPO_ROOT", Path(tmp)),
                patch.object(importlib.util, "find_spec", return_value=object()),
            ):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(0, docstring_gate.main())


    def test_tests_directory_is_scanned(self) -> None:
        """The top-level tests directory joins the scanner targets when present."""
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
                patch.object(docstring_gate, "REPO_ROOT", root),
                patch.object(subprocess, "run", side_effect=capturing_run),
                patch.object(importlib.util, "find_spec", return_value=object()),
            ):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(0, docstring_gate.main())
            self.assertEqual(2, len(commands))
            for command in commands:
                self.assertIn(".github/workflows/tools", command)
                self.assertIn("tests", command)


if __name__ == "__main__":
    unittest.main()
