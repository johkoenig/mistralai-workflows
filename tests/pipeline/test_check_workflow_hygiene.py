# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for the workflow hygiene check (EG-SEC-22)."""

import unittest

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_workflow_hygiene

CHECKOUT_OK = """permissions:
  contents: read
jobs:
  build:
    steps:
      - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6
        with:
          persist-credentials: false
"""


class PermissionTests(unittest.TestCase):
    """Exercise the EG-SEC-22 permission checks."""

    def test_compliant_workflow_passes(self) -> None:
        """Permissions block and persist-credentials false are accepted."""
        self.assertEqual([], check_workflow_hygiene.permissions_errors(CHECKOUT_OK))

    def test_missing_permissions_block_fails(self) -> None:
        """A workflow without a permissions block is reported."""
        content = CHECKOUT_OK.replace("permissions:\n  contents: read\n", "")
        errors = check_workflow_hygiene.permissions_errors(content)
        self.assertTrue(any("permissions" in error for error in errors))

    def test_checkout_without_persist_credentials_fails(self) -> None:
        """A checkout step without persist-credentials: false is reported."""
        content = CHECKOUT_OK.replace("          persist-credentials: false\n", "")
        errors = check_workflow_hygiene.permissions_errors(content)
        self.assertTrue(any("persist-credentials" in error for error in errors))


class RepositoryTests(unittest.TestCase):
    """The repository's own workflows satisfy the hygiene rule."""

    def test_repository_workflows_pass(self) -> None:
        """Root workflows declare permissions and pin checkout credentials."""
        files = check_workflow_hygiene.workflow_files()
        self.assertTrue(files, "no workflow files found — the check would run on nothing")
        for path in files:
            with open(path, encoding="utf-8") as workflow_file:
                content = workflow_file.read()
            self.assertEqual([], check_workflow_hygiene.permissions_errors(content), path)


if __name__ == "__main__":
    unittest.main()
