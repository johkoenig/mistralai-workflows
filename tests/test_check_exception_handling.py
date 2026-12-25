# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for the exception-safety gate (EG-COD-40)."""

import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_exception_handling


class ExceptionHandlingTests(unittest.TestCase):
    """Cover swallowed, reported, and justified exceptions."""

    def run_on(self, source: str) -> int:
        """Write source to a temporary file and run the gate on it.

        Args:
            source (str): Python source code to scan.

        Returns:
            int: The gate's exit code.
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.py"
            path.write_text(source, encoding="utf-8")
            return check_exception_handling.run_ruff(str(path))

    def test_blind_catch_fails(self) -> None:
        """A blind except Exception is a violation."""
        self.assertEqual(1, self.run_on("try:\n    pass\nexcept Exception:\n    pass\n"))

    def test_try_except_pass_fails(self) -> None:
        """Swallowing a broad exception with pass is a violation."""
        self.assertEqual(1, self.run_on("try:\n    pass\nexcept Exception:\n    pass\n"))

    def test_try_except_continue_fails(self) -> None:
        """Swallowing a broad exception with continue is a violation."""
        self.assertEqual(1, self.run_on("for item in []:\n    try:\n        pass\n    except Exception:\n        continue\n"))

    def test_narrow_catch_with_pass_passes(self) -> None:
        """A narrow catch is inside the trust boundary; reporting is a review matter."""
        self.assertEqual(0, self.run_on("try:\n    pass\nexcept ValueError:\n    pass\n"))

    def test_reported_exception_passes(self) -> None:
        """Catching narrowly and reporting is allowed."""
        self.assertEqual(0, self.run_on("try:\n    pass\nexcept ValueError as error:\n    print(error)\n"))

    def test_justified_noqa_passes(self) -> None:
        """A documented trust boundary exception with noqa is allowed."""
        source = "try:\n    pass\nexcept Exception:  # noqa: BLE001 - trust boundary\n    print('warning')\n"
        self.assertEqual(0, self.run_on(source))

    def test_repository_exceptions_are_never_swallowed(self) -> None:
        """The real tools pass the gate (dogfooding)."""
        self.assertEqual(0, check_exception_handling.main())


if __name__ == "__main__":
    unittest.main()
