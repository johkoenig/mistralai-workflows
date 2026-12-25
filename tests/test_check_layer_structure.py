# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for the layer structure gate (EG-COD-10)."""

import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_layer_structure


class LayerStructureTests(unittest.TestCase):
    """Cover production tools importing from the Test package."""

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
            return check_layer_structure.layer_errors(path)

    def test_import_from_test_fails(self) -> None:
        """A production tool importing the Test package is a violation."""
        for source in ("import Test\n", "from Test import helper\n", "from Test.helper import x\n"):
            with self.subTest(source=source):
                self.assertEqual(1, len(self.scan(source)))

    def test_own_module_imports_pass(self) -> None:
        """Production tools may import each other and the standard library."""
        self.assertEqual([], self.scan("import json\nimport release_tag\n"))

    def test_repository_layer_structure_is_enforced(self) -> None:
        """The real production tools pass the gate (dogfooding)."""
        self.assertEqual(0, check_layer_structure.main())


if __name__ == "__main__":
    unittest.main()
