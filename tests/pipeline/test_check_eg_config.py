# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_eg_config.py (ADR-0003)."""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_eg_config as chk
import eg_config


class MainTests(unittest.TestCase):
    """main wires config validation, exit codes, and messages together."""

    def run_main(self, root: Path, errors: list[str], config_error: bool = False) -> tuple[int, str]:
        """Run main() with a temporary repository root and mocked config_errors.

        Args:
            root (Path): Temporary repository root to validate.
            errors (list[str]): Errors that config_errors should return.
            config_error (bool): Whether config_errors raises ConfigError instead.

        Returns:
            tuple[int, str]: Exit code and captured standard output.
        """
        output = io.StringIO()
        side_effect = eg_config.ConfigError("broken config") if config_error else None
        with (
            mock.patch.object(chk, "REPO_ROOT", root),
            mock.patch.object(eg_config, "config_errors", return_value=errors, side_effect=side_effect),
            redirect_stdout(output),
        ):
            code = chk.main()
        return code, output.getvalue()

    def test_valid_config_passes(self) -> None:
        """A valid .eg.yaml exits 0 with a success message."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".eg.yaml").write_text("deviations: []\n", encoding="utf-8")
            code, out = self.run_main(root, [])
        self.assertEqual(code, 0)
        self.assertIn("EG config valid", out)

    def test_validation_errors_fail(self) -> None:
        """Validation errors are printed and exit 1."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".eg.yaml").write_text("deviations: []\n", encoding="utf-8")
            code, out = self.run_main(root, ["deviations[0]: unknown rule ID 'EG-DEV-99'"])
        self.assertEqual(code, 1)
        self.assertIn("unknown rule ID", out)

    def test_config_error_exits_2(self) -> None:
        """A configuration parsing error exits 2."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".eg.yaml").write_text("deviations: []\n", encoding="utf-8")
            code, out = self.run_main(root, [], config_error=True)
        self.assertEqual(code, 2)
        self.assertIn("broken config", out)

    def test_missing_config_passes_with_notice(self) -> None:
        """A missing .eg.yaml exits 0 with an info notice."""
        with tempfile.TemporaryDirectory() as tmp:
            code, out = self.run_main(Path(tmp), [])
        self.assertEqual(code, 0)
        self.assertIn("no .eg.yaml found", out)


if __name__ == "__main__":
    unittest.main()
