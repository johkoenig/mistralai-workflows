# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for .github/workflows/tools/check_version_history.py (EG-DEV-12)."""

import unittest

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_version_history as vh


class ParseVersionTests(unittest.TestCase):
    """Version parsing accepts final and dev PEP 440 forms."""

    def test_final_version(self) -> None:
        """A plain X.Y.Z version parses with no dev component."""
        self.assertEqual((0, 10, 2, None), vh.parse_version("0.10.2"))

    def test_dev_version(self) -> None:
        """A X.Y.Z.devN version parses with its dev number."""
        self.assertEqual((0, 10, 2, 0), vh.parse_version("0.10.2.dev0"))
        self.assertEqual((1, 2, 3, 42), vh.parse_version("1.2.3.dev42"))

    def test_invalid_version_rejected(self) -> None:
        """Malformed versions raise VersionError."""
        for bad in ["1.2", "1.2.3.4", "v1.2.3", "1.02.3", "1.2.3-dev0", ""]:
            with self.assertRaises(vh.VersionError, msg=bad):
                vh.parse_version(bad)


class CompareVersionsTests(unittest.TestCase):
    """Version comparison follows PEP 440 precedence for the repo subset."""

    def test_core_comparison(self) -> None:
        """The numeric core decides across different cores."""
        self.assertEqual(-1, vh.compare_versions("0.10.1", "0.10.2"))
        self.assertEqual(1, vh.compare_versions("0.10.3", "0.10.2"))
        self.assertEqual(-1, vh.compare_versions("0.9.9", "0.10.0"))

    def test_final_outranks_dev_of_same_core(self) -> None:
        """A final release outranks every dev release of the same core."""
        self.assertEqual(1, vh.compare_versions("0.10.2", "0.10.2.dev0"))
        self.assertEqual(-1, vh.compare_versions("0.10.2.dev0", "0.10.2"))

    def test_dev_number_comparison(self) -> None:
        """Dev releases of the same core compare by dev number."""
        self.assertEqual(-1, vh.compare_versions("0.10.2.dev0", "0.10.2.dev1"))
        self.assertEqual(1, vh.compare_versions("0.10.2.dev1", "0.10.2.dev0"))
        self.assertEqual(0, vh.compare_versions("0.10.2.dev0", "0.10.2.dev0"))

    def test_equal_final_versions(self) -> None:
        """Identical final versions compare equal."""
        self.assertEqual(0, vh.compare_versions("0.10.2", "0.10.2"))

    def test_dev_core_beats_lower_final(self) -> None:
        """A dev release with a higher core beats a lower final release."""
        self.assertEqual(1, vh.compare_versions("0.10.2.dev0", "0.10.1"))


class VersionIsPrereleaseTests(unittest.TestCase):
    """Prerelease detection identifies dev-suffixed versions."""

    def test_final_is_not_prerelease(self) -> None:
        """A suffix-less version is final."""
        self.assertFalse(vh.version_is_prerelease("0.10.2"))

    def test_dev_is_prerelease(self) -> None:
        """A .devN-suffixed version is a prerelease."""
        self.assertTrue(vh.version_is_prerelease("0.10.2.dev0"))


class RolloverErrorsTests(unittest.TestCase):
    """The EG-DEV-12 rollover and never-reduce checks."""

    def test_dev_to_dev_unchanged_passes(self) -> None:
        """An unchanged dev version is not a reduction."""
        self.assertEqual([], vh.rollover_errors("0.10.2.dev0", "0.10.2.dev0"))

    def test_dev_to_newer_dev_passes(self) -> None:
        """A newer dev version passes."""
        self.assertEqual([], vh.rollover_errors("0.10.2.dev0", "0.10.3.dev0"))

    def test_dev_to_stable_passes(self) -> None:
        """Dev-to-stable release path: final outranks its prereleases."""
        self.assertEqual([], vh.rollover_errors("0.10.2.dev0", "0.10.2"))

    def test_stable_to_newer_dev_passes(self) -> None:
        """Post-release rollover: stable base requires a newer dev head."""
        self.assertEqual([], vh.rollover_errors("0.10.1", "0.10.2.dev0"))

    def test_stable_to_unchanged_stable_fails(self) -> None:
        """A stable base with an unchanged stable head fails the rollover."""
        errors = vh.rollover_errors("0.10.1", "0.10.1")
        self.assertEqual(1, len(errors))
        self.assertIn("not a newer prerelease", errors[0])

    def test_stable_to_other_stable_fails(self) -> None:
        """A stable base with another stable head fails the rollover."""
        errors = vh.rollover_errors("0.10.1", "0.10.2")
        self.assertEqual(1, len(errors))
        self.assertIn("not a newer prerelease", errors[0])

    def test_version_reduction_fails(self) -> None:
        """A head lower than the base fails the never-reduce check."""
        errors = vh.rollover_errors("0.10.2.dev0", "0.10.1")
        self.assertEqual(1, len(errors))
        self.assertIn("never decrease", errors[0])

    def test_dev_base_lower_head_fails(self) -> None:
        """A head lower than a dev base also fails."""
        errors = vh.rollover_errors("0.10.2.dev0", "0.10.1.dev0")
        self.assertEqual(1, len(errors))
        self.assertIn("never decrease", errors[0])

    def test_invalid_version_fails_closed(self) -> None:
        """An invalid version produces an actionable error."""
        errors = vh.rollover_errors("not-a-version", "0.10.2.dev0")
        self.assertEqual(1, len(errors))
        self.assertIn("invalid version", errors[0])


if __name__ == "__main__":
    unittest.main()
