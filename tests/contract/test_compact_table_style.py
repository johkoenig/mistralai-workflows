# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Contract test for the compact Markdown table style (EG-DOC-31).

Every git-tracked Markdown document outside the excluded trees must already be
in the compact table form produced by the adopted EG compactor
(.github/workflows/tools/compact_tables.py): separator cells collapse to three
dashes without spaces (alignment colons preserved) and data rows shrink to
exactly the necessary width. The mdformat gate enforces the same style through
the repo-local parser extension tools/mdformat_tight_table_sep; this test proves
the committed state repo-wide and detects regressions with synthetic fixtures.

Exclusions mirror the repository's other Markdown gates:
- `.agents/` is vendored third-party content that must stay byte-identical.
- `.github/ISSUE_TEMPLATE/` carries YAML frontmatter, which is not CommonMark.

Synthetic fixtures prove that a padded table is detected, a compact table
passes, and a table inside a fenced code block stays literal.
"""

import subprocess
import unittest
from pathlib import Path

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import compact_tables

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
EXCLUDED_PREFIXES = (".agents/", ".github/ISSUE_TEMPLATE/")

ALIGNED_FIXTURE = """# T

| Name        | Value |
|-------------|-------|
| foo         | bar   |
"""

COMPACT_FIXTURE = """# T

| Name | Value |
|---|---|
| foo | bar |
"""

FENCED_ALIGNED_FIXTURE = """# T

```markdown
| Name        | Value |
|-------------|-------|
| foo         | bar   |
```
"""


def markdown_files() -> list[Path]:
    """Return all git-tracked Markdown files outside the excluded trees.

    Returns:
        list[Path]: Absolute paths of the Markdown documents under contract.
    """
    result = subprocess.run(
        ["git", "ls-files", "*.md"],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    files = []
    for relative in result.stdout.splitlines():
        if relative.startswith(EXCLUDED_PREFIXES):
            continue
        files.append(REPOSITORY_ROOT / relative)
    return files


def read_lf(path: Path) -> str:
    """Read one file with normalized LF line endings.

    Args:
        path (Path): File to read.

    Returns:
        str: File content with LF line endings.
    """
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def compacted(content: str) -> str:
    """Compact the tables of one document with the adopted EG compactor.

    Args:
        content (str): Document content with LF line endings.

    Returns:
        str: Document content with tables in compact form.
    """
    return "".join(compact_tables.compact_lines(content.splitlines(keepends=True)))


class CompactStyleContractTests(unittest.TestCase):
    """Every tracked Markdown document is already in the compact table form."""

    def test_tracked_markdown_files_are_compact(self) -> None:
        """Idempotence: compacting changes no line of any tracked document."""
        for path in markdown_files():
            with self.subTest(file=str(path)):
                content = read_lf(path)
                self.assertEqual(
                    content,
                    compacted(content),
                    f"{path} contains tables outside the compact EG-DOC-31 form",
                )


class CompactStyleFixtureTests(unittest.TestCase):
    """Synthetic fixtures prove detection of each defect pattern."""

    def test_aligned_table_is_detected(self) -> None:
        """A padded, aligned table does not survive compaction unchanged."""
        self.assertNotEqual(ALIGNED_FIXTURE, compacted(ALIGNED_FIXTURE))

    def test_compact_table_passes(self) -> None:
        """An already compact table is idempotent."""
        self.assertEqual(COMPACT_FIXTURE, compacted(COMPACT_FIXTURE))

    def test_fenced_table_stays_literal(self) -> None:
        """An aligned table inside a fence is literal and passes unchanged."""
        self.assertEqual(FENCED_ALIGNED_FIXTURE, compacted(FENCED_ALIGNED_FIXTURE))


if __name__ == "__main__":
    unittest.main()
