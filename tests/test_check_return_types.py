# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for the distinct return type gate (EG-COD-31)."""

import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_return_types


class ReturnTypeTests(unittest.TestCase):
    """Cover banned and allowed return annotations."""

    def scan(self, source: str) -> list[str]:
        """Write source to a temporary file and scan it.

        Args:
            source (str): Python source code to scan.

        Returns:
            list[str]: The violations reported for the temporary file.
        """
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.py"
            path.write_text(source, encoding="utf-8")
            return check_return_types.return_type_errors(path)

    def test_banned_return_annotations_fail(self) -> None:
        """Any, object, and bare generics as return annotations are violations."""
        for annotation in ("Any", "object", "dict", "list"):
            with self.subTest(annotation=annotation):
                errors = self.scan(f"def f() -> {annotation}:\n    return None\n")
                self.assertEqual(1, len(errors))

    def test_distinct_return_annotations_pass(self) -> None:
        """Parameterized generics, unions, and concrete types are allowed."""
        for annotation in ("list[str]", "dict[str, int] | None", "str", "list[object]"):
            with self.subTest(annotation=annotation):
                self.assertEqual([], self.scan(f"def f() -> {annotation}:\n    return None\n"))

    def test_functions_without_annotation_pass(self) -> None:
        """Functions without a return annotation carry no violation."""
        self.assertEqual([], self.scan("def f():\n    return None\n"))

    def test_repository_return_types_are_distinct(self) -> None:
        """The real production tools pass the gate (dogfooding)."""
        self.assertEqual(0, check_return_types.main())


if __name__ == "__main__":
    unittest.main()
