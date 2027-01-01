# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for the changelog structure check (EG-DOC-41)."""

import unittest
from pathlib import Path

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_changelog

VALID = """# Changelog

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

## [1.1.0] - 2026-12-21

### Added

- Something ([#1](https://example.com/issues/1))

## [1.0.0] - 2026-12-19

### Added

- Initial release

[1.1.0]: https://example.com/releases/tag/v1.1.0
[1.0.0]: https://example.com/releases/tag/v1.0.0
"""

RELEASE_STATE = """# Changelog

## [1.2.0] - 2026-12-28

### Added

- Something ([#1](https://example.com/issues/1))

## [1.1.0] - 2026-12-21

### Added

- Something ([#1](https://example.com/issues/1))

## [1.0.0] - 2026-12-19

### Added

- Initial release

[1.2.0]: https://example.com/releases/tag/v1.2.0
[1.1.0]: https://example.com/releases/tag/v1.1.0
[1.0.0]: https://example.com/releases/tag/v1.0.0
"""


class ChangelogTests(unittest.TestCase):
    """Exercise the Keep-a-Changelog structure checks."""

    def test_valid_changelog_passes(self) -> None:
        """A well-formed changelog is accepted."""
        self.assertEqual([], check_changelog.changelog_errors(VALID))

    def test_missing_unreleased_fails(self) -> None:
        """A changelog without an Unreleased heading is reported."""
        content = VALID.replace("## [Unreleased]", "## [1.2.0] - 2026-12-22", 1)
        errors = check_changelog.changelog_errors(content)
        self.assertTrue(any("Unreleased" in error for error in errors))

    def test_release_state_without_unreleased_passes(self) -> None:
        """A rolled-over changelog without Unreleased passes in the release state."""
        errors = check_changelog.changelog_errors(RELEASE_STATE, project_version="1.2.0")
        self.assertEqual([], errors)

    def test_missing_unreleased_with_dev_version_fails(self) -> None:
        """Without Unreleased and a dev project version, the heading is still required."""
        errors = check_changelog.changelog_errors(RELEASE_STATE, project_version="1.2.1.dev0")
        self.assertTrue(any("Unreleased" in error for error in errors))

    def test_missing_unreleased_with_version_mismatch_fails(self) -> None:
        """Without Unreleased and a mismatching project version, the heading is required."""
        errors = check_changelog.changelog_errors(RELEASE_STATE, project_version="9.9.9")
        self.assertTrue(any("Unreleased" in error for error in errors))

    def test_missing_category_fails(self) -> None:
        """An Unreleased section without all six categories is reported."""
        content = VALID.replace("### Security\n", "", 1)
        errors = check_changelog.changelog_errors(content)
        self.assertTrue(any("Security" in error for error in errors))

    def test_versions_not_newest_first_fails(self) -> None:
        """Release sections out of order are reported."""
        content = VALID.replace("## [1.1.0] - 2026-12-21", "## [0.9.0] - 2026-12-21", 1)
        errors = check_changelog.changelog_errors(content)
        self.assertTrue(any("newest first" in error for error in errors))

    def test_repository_changelog_passes(self) -> None:
        """The repository's own changelog satisfies the structure."""
        changelog_path = Path(__file__).resolve().parents[2] / check_changelog.CHANGELOG
        with open(changelog_path, encoding="utf-8") as changelog_file:
            self.assertEqual([], check_changelog.changelog_errors(changelog_file.read()))

    def with_section(self, section: str) -> str:
        """Insert a 1.3.0 release section (in scope, newer than the baseline) into VALID.

        Args:
            section (str): Release section text to insert ahead of the 1.1.0 release.

        Returns:
            str: The VALID changelog content with the additional section.
        """
        return VALID.replace("## [1.1.0] - 2026-12-21", section + "\n## [1.1.0] - 2026-12-21", 1)

    def test_compliant_entry_in_scope_passes(self) -> None:
        """A short entry with a ticket reference in an in-scope release passes."""
        section = "## [1.3.0] - 2026-12-22\n\n### Added\n\n- Feature ([#5](https://example.com/issues/5))\n"
        self.assertEqual([], check_changelog.changelog_errors(self.with_section(section)))

    def test_long_entry_in_scope_fails(self) -> None:
        """An entry longer than two lines in an in-scope release is reported."""
        section = (
            "## [1.3.0] - 2026-12-22\n\n### Added\n\n- A very long entry that wraps\n"
            "  over one continuation line and\n"
            "  over a second continuation line ([#5](https://example.com/issues/5))\n"
        )
        errors = check_changelog.changelog_errors(self.with_section(section))
        self.assertTrue(any("at most two" in error for error in errors))

    def test_entry_without_ticket_in_scope_fails(self) -> None:
        """An entry without a ticket reference in an in-scope release is reported."""
        section = "## [1.3.0] - 2026-12-22\n\n### Added\n\n- Feature without reference\n"
        errors = check_changelog.changelog_errors(self.with_section(section))
        self.assertTrue(any("ticket" in error for error in errors))

    def test_pre_baseline_history_is_grandfathered(self) -> None:
        """Entries in releases at or below the baseline are not entry-checked."""
        # VALID contains '## [1.0.0]' with '- Initial release' (no ticket ref);
        # 1.0.0 is at or below BASELINE_VERSION, so it stays exempt.
        self.assertEqual([], check_changelog.changelog_errors(VALID))
        self.assertEqual((1, 2, 0), check_changelog.BASELINE_VERSION)

    def test_unreleased_entry_without_ticket_fails(self) -> None:
        """An Unreleased entry without a ticket reference is reported."""
        content = VALID.replace("### Added\n", "### Added\n\n- Unreleased feature without ref\n", 1)
        errors = check_changelog.changelog_errors(content)
        self.assertTrue(any("ticket" in error for error in errors))

    def test_unreleased_long_entry_fails(self) -> None:
        """An Unreleased entry longer than two lines is reported."""
        content = VALID.replace(
            "### Added\n",
            "### Added\n\n- Long unreleased entry that wraps\n  over one continuation line and\n  over a second continuation line ([#7](https://example.com/issues/7))\n",
            1,
        )
        errors = check_changelog.changelog_errors(content)
        self.assertTrue(any("at most two" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
