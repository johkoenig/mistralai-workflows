# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_docstrings.py (EG-COD-60). Synthetic data only.

The RuleExampleTests additionally extract the good Python example from
rules/EG-COD-60.md and run it through the pinned pydoclint configuration, so
the rule example cannot drift from the gate it documents.
"""

import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_docstrings as docstring_gate

RULE_FILE = Path(__file__).resolve().parents[1] / "rules" / "EG-COD-60.md"
PYDOCLINT_FLAGS = ["--style=google", "--skip-checking-short-docstrings=False", "--allow-init-docstring=True"]
SYNTHETIC_NO_TYPE_HINTS = '''def calculate_total(prices: list[float], tax_rate: float) -> float:
    """Calculate the total price including tax.

    Args:
        prices: List of individual item prices.
        tax_rate: Tax rate as a decimal (e.g., 0.19 for 19%).

    Returns:
        Total price including tax.
    """
    return sum(prices) * (1 + tax_rate)
'''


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


def extract_python_example(rule_text: str, heading: str) -> str:
    """Extract the fenced Python example that follows a heading.

    Args:
        rule_text (str): Markdown content of the rule file.
        heading (str): Exact heading line that introduces the example.

    Returns:
        str: Python source of the first fenced python block after the heading.

    Raises:
        ValueError: When the heading, the opening fence, or the closing fence is missing.
    """
    lines = rule_text.splitlines()
    if heading not in lines:
        raise ValueError(f"heading not found: {heading}")
    start = lines.index(heading)
    opening = next(
        (index for index in range(start + 1, len(lines)) if lines[index].startswith("```python")),
        None,
    )
    if opening is None:
        raise ValueError(f"no python fence after heading: {heading}")
    closing = next(
        (index for index in range(opening + 1, len(lines)) if lines[index].strip() == "```"),
        None,
    )
    if closing is None:
        raise ValueError(f"unclosed python fence after heading: {heading}")
    return "\n".join(lines[opening + 1 : closing]) + "\n"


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


@unittest.skipUnless(
    importlib.util.find_spec("pydoclint") is not None,
    "pydoclint is not installed; install the pinned CI toolchain (requirements-ci.txt)",
)
class RuleExampleTests(unittest.TestCase):
    """The good Python example of EG-COD-60 passes the enforced pydoclint configuration."""

    def run_pydoclint(self, source: str) -> subprocess.CompletedProcess[str]:
        """Run the pinned pydoclint configuration over one Python source.

        Args:
            source (str): Python source text to check.

        Returns:
            subprocess.CompletedProcess[str]: The pydoclint process result.
        """
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "example.py"
            target.write_text(source, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-m", "pydoclint.main", *PYDOCLINT_FLAGS, str(target)],
                capture_output=True,
                text=True,
                cwd=tmp,
            )

    def test_good_python_example_passes_gate(self) -> None:
        """The good Python example of EG-COD-60 passes the pinned pydoclint flags."""
        example = extract_python_example(RULE_FILE.read_text(encoding="utf-8"), "### ✅ Good (Python)")
        result = self.run_pydoclint(example)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_python_example_without_type_hints_fails_gate(self) -> None:
        """A synthetic example without docstring type hints fails the pinned pydoclint flags."""
        result = self.run_pydoclint(SYNTHETIC_NO_TYPE_HINTS)
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertIn("DOC109", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
