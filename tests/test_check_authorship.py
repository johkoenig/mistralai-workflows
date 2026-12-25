# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_authorship.py (EG-SEC-12). Synthetic data only."""

import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_authors
import check_authorship as authorship

IDENTITIES = [("Jane Doe", "jane@example.com")]


class IdentityPatternsTests(unittest.TestCase):
    """Name patterns match whole names only; email patterns match the address."""

    def test_name_matches_whole_word(self) -> None:
        patterns = authorship.identity_patterns(IDENTITIES)
        name_pattern = dict(patterns)["Jane Doe"]
        self.assertTrue(name_pattern.search("Deciders: Jane Doe (owner)"))
        self.assertFalse(name_pattern.search("Jane Doeman wrote this"))

    def test_email_pattern_matches_address(self) -> None:
        patterns = authorship.identity_patterns(IDENTITIES)
        email_pattern = dict(patterns)["jane@example.com"]
        self.assertTrue(email_pattern.search("contact jane@example.com for details"))


class AllowedLocationTests(unittest.TestCase):
    """Only SPDX headers and ADR Deciders lines are exempt."""

    def test_spdx_header_line_is_exempt(self) -> None:
        line = "SPDX-FileCopyrightText: 2026 Jane Doe"
        self.assertTrue(authorship.allowed_location("src/code.py", line))

    def test_adr_deciders_line_is_exempt(self) -> None:
        line = "- Deciders: Jane Doe (project owner)"
        self.assertTrue(authorship.allowed_location("docs/adr/0001-example.md", line))

    def test_adr_other_line_is_not_exempt(self) -> None:
        line = "Jane Doe proposed this option."
        self.assertFalse(authorship.allowed_location("docs/adr/0001-example.md", line))

    def test_deciders_line_outside_adr_is_not_exempt(self) -> None:
        line = "- Deciders: Jane Doe (project owner)"
        self.assertFalse(authorship.allowed_location("README.md", line))

    def test_plain_line_is_not_exempt(self) -> None:
        self.assertFalse(authorship.allowed_location("README.md", "written by Jane Doe"))


class CheckTextTests(unittest.TestCase):
    """Findings are reported per line outside allowed places."""

    def setUp(self) -> None:
        self.patterns = authorship.identity_patterns(IDENTITIES)

    def test_clean_text_passes(self) -> None:
        self.assertEqual([], authorship.check_text("just some prose\n", "a.md", self.patterns))

    def test_name_in_prose_fails(self) -> None:
        errors = authorship.check_text("written by Jane Doe\n", "a.md", self.patterns)
        self.assertEqual(1, len(errors))
        self.assertIn("a.md:1", errors[0])

    def test_email_in_prose_fails(self) -> None:
        errors = authorship.check_text("mail jane@example.com\n", "a.md", self.patterns)
        self.assertEqual(1, len(errors))

    def test_name_on_spdx_line_passes(self) -> None:
        text = "# SPDX-FileCopyrightText: 2026 Jane Doe\n"
        self.assertEqual([], authorship.check_text(text, "a.py", self.patterns))

    def test_name_on_adr_deciders_line_passes(self) -> None:
        text = "- Deciders: Jane Doe (project owner)\n"
        self.assertEqual([], authorship.check_text(text, "docs/adr/0001-x.md", self.patterns))

    def test_name_in_adr_body_fails(self) -> None:
        text = "- Deciders: Jane Doe\n\nJane Doe drove the decision.\n"
        errors = authorship.check_text(text, "docs/adr/0001-x.md", self.patterns)
        self.assertEqual(1, len(errors))
        self.assertIn(":3", errors[0])


class MainTests(unittest.TestCase):
    """The CLI scans tracked files; AUTHORS.md itself is exempt."""

    def run_main(self, root: Path, files: dict[str, str], authors: list[tuple[str, str]]) -> int:
        """Run main() against a synthetic repository tree.

        Args:
            root (Path): Temporary repository root.
            files (dict[str, str]): Mapping of relative path to content for tracked files.
            authors (list[tuple[str, str]]): Git author identities to scan for.

        Returns:
            int: The exit code of main().
        """
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        listed = "".join(f"{name}\n" for name in files)
        with (
            patch.object(authorship, "REPO_ROOT", root),
            patch.object(check_authors, "git_authors", return_value=authors),
            patch.object(subprocess, "run") as run,
        ):
            run.return_value = subprocess.CompletedProcess(["git", "ls-files"], 0, stdout=listed, stderr="")
            with redirect_stdout(io.StringIO()):
                return authorship.main()

    def test_clean_repo_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = self.run_main(Path(tmp), {"note.md": "just prose\n"}, IDENTITIES)
            self.assertEqual(0, code)

    def test_authors_file_is_exempt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            files = {"AUTHORS.md": "- Jane Doe\n", "note.md": "prose\n"}
            self.assertEqual(0, self.run_main(Path(tmp), files, IDENTITIES))

    def test_finding_returns_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = self.run_main(Path(tmp), {"note.md": "by Jane Doe\n"}, IDENTITIES)
            self.assertEqual(1, code)

    def test_adr_deciders_line_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            files = {"docs/adr/0001-x.md": "- Deciders: Jane Doe\n"}
            self.assertEqual(0, self.run_main(Path(tmp), files, IDENTITIES))

    def test_git_failure_returns_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.object(authorship, "REPO_ROOT", Path(tmp)),
                patch.object(check_authors, "git_authors", side_effect=RuntimeError("boom")),
            ):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(2, authorship.main())

    def test_no_identities_skips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(0, self.run_main(Path(tmp), {"note.md": "by Jane Doe\n"}, []))


if __name__ == "__main__":
    unittest.main()
