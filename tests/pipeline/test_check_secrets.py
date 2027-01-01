# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_secrets.py (EG-SEC-10). Synthetic data only."""

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_secrets as secrets


class CheckTextTests(unittest.TestCase):
    """Secret patterns detect material; the pragma exempts synthetic data."""

    def test_clean_text_passes(self) -> None:
        self.assertEqual([], secrets.check_text("just some prose\n", "a.md"))

    def test_private_key_block_fails(self) -> None:
        text = "-----BEGIN RSA PRIVATE KEY-----\n"  # secrets-scan: allow (synthetic fixture) gitleaks:allow
        errors = secrets.check_text(text, "key.pem")
        self.assertTrue(any("private-key" in error for error in errors))

    def test_github_token_fails(self) -> None:
        text = "token = 'ghp_abcdefghijklmnopqrstuvwxyz0123456789'\n"  # secrets-scan: allow (synthetic fixture) gitleaks:allow
        errors = secrets.check_text(text, "config.py")
        self.assertTrue(any("github-token" in error for error in errors))

    def test_aws_key_fails(self) -> None:
        text = "key = 'AKIAABCDEFGHIJKLMNOP'\n"  # secrets-scan: allow (synthetic fixture) gitleaks:allow
        errors = secrets.check_text(text, "config.py")
        self.assertTrue(any("aws-access-key" in error for error in errors))

    def test_generic_assignment_fails(self) -> None:
        text = "password: 'supersecretvalue123'\n"  # secrets-scan: allow (synthetic fixture) gitleaks:allow
        errors = secrets.check_text(text, "config.yml")
        self.assertTrue(any("generic-assignment" in error for error in errors))

    def test_pragma_exempts_synthetic_data(self) -> None:
        text = "token = 'ghp_abcdefghijklmnopqrstuvwxyz0123456789'  # secrets-scan: allow (synthetic)\n"  # gitleaks:allow
        self.assertEqual([], secrets.check_text(text, "test_fixture.py"))

    def test_short_assignments_do_not_match(self) -> None:
        text = "password: 'short'\ntoken: \"abc\"\n"
        self.assertEqual([], secrets.check_text(text, "config.yml"))

    def test_match_text_is_not_echoed(self) -> None:
        """Findings name file, line, and pattern only, never the secret itself."""
        text = "token = 'ghp_abcdefghijklmnopqrstuvwxyz0123456789'\n"  # secrets-scan: allow (synthetic fixture) gitleaks:allow
        errors = secrets.check_text(text, "config.py")
        self.assertFalse(any("ghp_abcdef" in error for error in errors))


class MainTests(unittest.TestCase):
    """The CLI scans git-tracked files."""

    def test_git_failure_returns_2(self) -> None:
        with patch("subprocess.run") as run:
            run.return_value.returncode = 1
            run.return_value.stderr = "boom"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(2, secrets.main())


class RepositoryTests(unittest.TestCase):
    """The real repository stores no secret material (EG-SEC-10)."""

    def test_repository_has_no_secrets(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            code = secrets.main()
        self.assertEqual(code, 0, output.getvalue())


if __name__ == "__main__":
    unittest.main()
