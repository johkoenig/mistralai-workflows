# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_authors.py (EG-LAW-20). Synthetic data only."""

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_authors as authors


class IsHumanAuthorTests(unittest.TestCase):
    """Bot and AI tool identities are filtered out."""

    def test_human_passes(self) -> None:
        self.assertTrue(authors.is_human_author("Jane Doe", "jane@example.com"))

    def test_bot_filtered(self) -> None:
        self.assertFalse(authors.is_human_author("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com"))

    def test_ai_tool_name_filtered(self) -> None:
        self.assertFalse(authors.is_human_author("Mistral Vibe", "someone@example.com"))

    def test_ai_tool_email_domain_filtered(self) -> None:
        self.assertFalse(authors.is_human_author("Vibe Nuage Agent", "vibe@mistral.ai"))


class DeriveHandleTests(unittest.TestCase):
    """GitHub handles are derived offline from both noreply email formats."""

    def test_id_plus_handle_format(self) -> None:
        self.assertEqual("maxm", authors.derive_handle("12345+maxm@users.noreply.github.com"))

    def test_handle_only_format(self) -> None:
        self.assertEqual("maxm", authors.derive_handle("maxm@users.noreply.github.com"))

    def test_non_noreply_returns_none(self) -> None:
        self.assertIsNone(authors.derive_handle("jane@example.com"))

    def test_case_preserved(self) -> None:
        self.assertEqual("JohnDoe", authors.derive_handle("123+JohnDoe@users.noreply.github.com"))


class ParseAuthorsMdTests(unittest.TestCase):
    """AUTHORS.md entries are parsed into (display name, handle) pairs."""

    def test_entry_with_handle(self) -> None:
        text = "- Max Mustermann ([@maxm](https://github.com/maxm))\n"
        entries = authors.parse_authors_md(text)
        self.assertEqual([("Max Mustermann", "maxm")], entries)

    def test_entry_without_handle(self) -> None:
        text = "- Jane Doe\n"
        entries = authors.parse_authors_md(text)
        self.assertEqual([("Jane Doe", None)], entries)

    def test_multiple_entries(self) -> None:
        text = "- Jane Doe ([@jane](https://github.com/jane))\n- John Smith\n"
        entries = authors.parse_authors_md(text)
        self.assertEqual([("Jane Doe", "jane"), ("John Smith", None)], entries)

    def test_non_entry_lines_ignored(self) -> None:
        text = "# Authors\n\nSome prose.\n- Jane Doe ([@jane](https://github.com/jane))\n"
        entries = authors.parse_authors_md(text)
        self.assertEqual([("Jane Doe", "jane")], entries)

    def test_name_normalized_to_nfc(self) -> None:
        # Decomposed umlaut (a + combining diaeresis) should be normalized to NFC
        text = "- Erika Mu\u0308ller\n"
        entries = authors.parse_authors_md(text)
        self.assertEqual("Erika Müller", entries[0][0])


class NormalizeUmlautTests(unittest.TestCase):
    """Umlaut normalization maps ä→ae, ö→oe, ü→ue, then casefold()."""

    def test_umlauts_mapped(self) -> None:
        self.assertEqual("erika mueller", authors.normalize_umlaut("Erika Müller"))

    def test_eszett_unchanged(self) -> None:
        self.assertEqual("groß", authors.normalize_umlaut("Groß"))

    def test_whitespace_collapsed(self) -> None:
        self.assertEqual("jane doe", authors.normalize_umlaut("  Jane   Doe  "))

    def test_casefolded(self) -> None:
        self.assertEqual("jane doe", authors.normalize_umlaut("JANE DOE"))


class MaskEmailTests(unittest.TestCase):
    """Email addresses are masked in error output."""

    def test_email_masked(self) -> None:
        self.assertEqual("***@example.com", authors.mask_email("jane@example.com"))

    def test_no_at_sign(self) -> None:
        self.assertEqual("***", authors.mask_email("not-an-email"))


class ResolveIdentityTests(unittest.TestCase):
    """The hierarchical resolver walks stages in order and fails closed."""

    def test_stage1_handle_match(self) -> None:
        entries = [("Max Mustermann", "maxm")]
        stage, matched, _ = authors.resolve_identity(
            "Max Mustermann", "12345+maxm@users.noreply.github.com", entries
        )
        self.assertEqual("handle", stage)
        self.assertEqual(("Max Mustermann", "maxm"), matched)

    def test_stage1_handle_case_insensitive(self) -> None:
        entries = [("John Doe", "JohnDoe")]
        stage, matched, _ = authors.resolve_identity(
            "John Doe", "123+johndoe@users.noreply.github.com", entries
        )
        self.assertEqual("handle", stage)
        self.assertEqual(("John Doe", "JohnDoe"), matched)

    def test_stage1_unknown_handle_fails_immediately(self) -> None:
        # Even though the display name matches, an unknown handle fails without name fallback
        entries = [("Jane Doe", "janedoe")]
        stage, matched, _ = authors.resolve_identity(
            "Jane Doe", "123+unknownhandle@users.noreply.github.com", entries
        )
        self.assertEqual("handle-unknown", stage)
        self.assertIsNone(matched)

    def test_stage1_ambiguous_handle(self) -> None:
        entries = [("Jane Doe", "jane"), ("Jane Smith", "JANE")]
        stage, matched, candidates = authors.resolve_identity(
            "Jane Doe", "123+jane@users.noreply.github.com", entries
        )
        self.assertEqual("handle-ambiguous", stage)
        self.assertIsNone(matched)
        self.assertEqual(2, len(candidates))

    def test_stage2_exact_name(self) -> None:
        entries = [("Jane Doe", None)]
        stage, matched, _ = authors.resolve_identity("Jane Doe", "jane@example.com", entries)
        self.assertEqual("exact", stage)
        self.assertEqual(("Jane Doe", None), matched)

    def test_stage2_exact_ambiguous(self) -> None:
        entries = [("Jane Doe", None), ("Jane Doe", "jane")]
        stage, matched, candidates = authors.resolve_identity("Jane Doe", "jane@example.com", entries)
        self.assertEqual("exact-ambiguous", stage)
        self.assertEqual(2, len(candidates))

    def test_stage3_casefold(self) -> None:
        entries = [("Jane Doe", None)]
        stage, matched, _ = authors.resolve_identity("JANE DOE", "jane@example.com", entries)
        self.assertEqual("casefold", stage)
        self.assertEqual(("Jane Doe", None), matched)

    def test_stage3_casefold_ambiguous(self) -> None:
        entries = [("Jane Doe", None), ("JANE DOE", None)]
        stage, matched, candidates = authors.resolve_identity("jane doe", "jane@example.com", entries)
        self.assertEqual("casefold-ambiguous", stage)
        self.assertEqual(2, len(candidates))

    def test_stage4_umlaut(self) -> None:
        entries = [("Erika Mueller", None)]
        stage, matched, _ = authors.resolve_identity("Erika Müller", "erika@example.com", entries)
        self.assertEqual("umlaut", stage)
        self.assertEqual(("Erika Mueller", None), matched)

    def test_stage4_umlaut_reverse(self) -> None:
        entries = [("Erika Müller", None)]
        stage, matched, _ = authors.resolve_identity("Erika Mueller", "erika@example.com", entries)
        self.assertEqual("umlaut", stage)

    def test_stage4_eszett_not_normalized(self) -> None:
        # ß must NOT match ss
        entries = [("Grosz", None)]
        stage, matched, _ = authors.resolve_identity("Groß", "g@example.com", entries)
        self.assertEqual("unresolved", stage)
        self.assertIsNone(matched)

    def test_stage4_umlaut_ambiguous(self) -> None:
        entries = [("Erika Mueller", None), ("Erika Müller", None)]
        stage, matched, candidates = authors.resolve_identity("Erika Müller", "erika@example.com", entries)
        # Exact stage matches "Erika Müller" uniquely, so this is exact, not umlaut-ambiguous
        self.assertEqual("exact", stage)

    def test_stage5_unresolved(self) -> None:
        entries = [("Someone Else", None)]
        stage, matched, _ = authors.resolve_identity("Jane Doe", "jane@example.com", entries)
        self.assertEqual("unresolved", stage)
        self.assertIsNone(matched)

    def test_no_weaker_stage_after_ambiguity(self) -> None:
        # Two exact matches: must fail at exact stage, not continue to casefold
        entries = [("Jane Doe", None), ("Jane Doe", None)]
        stage, matched, _ = authors.resolve_identity("Jane Doe", "jane@example.com", entries)
        self.assertEqual("exact-ambiguous", stage)

    def test_distinct_handles_stay_distinct(self) -> None:
        # Same display name, different handles: each needs its own entry
        entries = [("Jane Doe", "jane1")]
        stage, matched, _ = authors.resolve_identity(
            "Jane Doe", "123+jane2@users.noreply.github.com", entries
        )
        self.assertEqual("handle-unknown", stage)


class CheckIdentitiesTests(unittest.TestCase):
    """End-to-end identity checking with error reporting."""

    def test_all_resolved(self) -> None:
        authors_list = [("Max Mustermann", "12345+maxm@users.noreply.github.com")]
        entries = [("Max Mustermann", "maxm")]
        errors, resolved = authors.check_identities(authors_list, entries)
        self.assertEqual([], errors)
        self.assertEqual(1, resolved)

    def test_unresolved_produces_error(self) -> None:
        authors_list = [("Jane Doe", "jane@example.com")]
        entries: list[tuple[str, str | None]] = []
        errors, resolved = authors.check_identities(authors_list, entries)
        self.assertEqual(1, len(errors))
        self.assertIn("unresolved", errors[0])
        self.assertIn("***@example.com", errors[0])  # email masked
        self.assertNotIn("jane@example.com", errors[0])  # raw email not leaked
        self.assertEqual(0, resolved)

    def test_unknown_handle_produces_error(self) -> None:
        authors_list = [("Jane Doe", "123+unknown@users.noreply.github.com")]
        entries = [("Jane Doe", "janedoe")]
        errors, _ = authors.check_identities(authors_list, entries)
        self.assertEqual(1, len(errors))
        self.assertIn("handle", errors[0])
        self.assertIn("@unknown", errors[0])

    def test_ambiguous_produces_error_with_candidates(self) -> None:
        authors_list = [("Jane Doe", "jane@example.com")]
        entries = [("Jane Doe", None), ("Jane Doe", "other")]
        errors, _ = authors.check_identities(authors_list, entries)
        self.assertEqual(1, len(errors))
        self.assertIn("ambiguous", errors[0])
        self.assertIn("'Jane Doe'", errors[0])

    def test_bots_and_ai_filtered(self) -> None:
        authors_list = [
            ("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com"),
            ("Mistral Vibe", "vibe@mistral.ai"),
            ("Jane Doe", "jane@example.com"),
        ]
        entries = [("Jane Doe", None)]
        errors, resolved = authors.check_identities(authors_list, entries)
        self.assertEqual([], errors)
        self.assertEqual(1, resolved)


class MainTests(unittest.TestCase):
    """The CLI compares git history against AUTHORS.md."""

    def test_git_failure_returns_2(self) -> None:
        with patch.object(authors, "git_authors", side_effect=RuntimeError("boom")):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(2, authors.main())

    def test_missing_authors_file_returns_1(self) -> None:
        with patch.object(authors, "REPO_ROOT") as mock_root:
            mock_root.__truediv__ = lambda self, x: mock_root
            mock_root.is_file = lambda: False
            with redirect_stdout(io.StringIO()):
                self.assertEqual(1, authors.main())


class RepositoryTests(unittest.TestCase):
    """The real repository names every human contributor (EG-LAW-20)."""

    def test_repository_authors_are_named(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            code = authors.main()
        self.assertEqual(code, 0, output.getvalue())


if __name__ == "__main__":
    unittest.main()
