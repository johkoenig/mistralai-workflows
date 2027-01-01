# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for the action pinning check (EG-SEC-21)."""

import unittest

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_action_pins

SHA = "d23441a48e516b6c34aea4fa41551a30e30af803"


class PinTests(unittest.TestCase):
    """Exercise the action pinning checks with synthetic workflow content."""

    def test_full_sha_pin_passes(self) -> None:
        """A full 40-character SHA pin with version comment is accepted."""
        content = f"- uses: actions/checkout@{SHA} # v6\n"
        self.assertEqual([], check_action_pins.pin_errors(content))

    def test_tag_pin_fails(self) -> None:
        """A mutable tag pin is reported with its line number."""
        content = "- uses: actions/checkout@v6\n"
        errors = check_action_pins.pin_errors(content)
        self.assertEqual(1, len(errors))
        self.assertIn("line 1", errors[0])
        self.assertIn("EG-SEC-21", errors[0])

    def test_branch_pin_fails(self) -> None:
        """A branch pin is reported."""
        content = "- uses: actions/checkout@main\n"
        self.assertEqual(1, len(check_action_pins.pin_errors(content)))

    def test_short_sha_fails(self) -> None:
        """A shortened SHA is not a full pin and is reported."""
        content = f"- uses: actions/checkout@{SHA[:7]}\n"
        self.assertEqual(1, len(check_action_pins.pin_errors(content)))

    def test_local_action_is_exempt(self) -> None:
        """Local actions need no remote pin."""
        content = "- uses: ./.github/actions/local\n"
        self.assertEqual([], check_action_pins.pin_errors(content))

    def test_repository_workflows_pass(self) -> None:
        """The repository's own workflows pin every action to a full SHA."""
        import os

        for name in sorted(os.listdir(check_action_pins.WORKFLOWS_DIR)):
            if not name.endswith((".yml", ".yaml")):
                continue
            path = os.path.join(check_action_pins.WORKFLOWS_DIR, name)
            with open(path, encoding="utf-8") as workflow_file:
                self.assertEqual([], check_action_pins.pin_errors(workflow_file.read()), path)


if __name__ == "__main__":
    unittest.main()
