# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Contract test for the Markdown fence style (EG-DOC-30/31, issue #309).

Adapted from the Engineering Guidelines catalog test `tests/test_rule_example_fences.py`
(EG 2.1.0, issue #173). Code in Markdown must be fenced consistently: fenced code
blocks with backticks (never indented code blocks or tilde fences), a language
identifier on the opening fence, a bare closing fence, and one fence per example.
The merged-fence pattern — an outer fence with four or more backticks wrapping
several examples — is forbidden because under CommonMark a closing fence needs at
least as many backticks as the opening fence, so inner separators, good/bad
headings, and following rule sections are swallowed into a single rendered code
block. Fenced content is literal and never rewritten by formatters or compactors.

This test parses every git-tracked Markdown document with the pinned CommonMark
parser and fails on any violation. Exclusions, mirroring the repository's other
Markdown gates:

- `rules/` and `.agents/` are vendored third-party content that must stay
  byte-identical; re-vendoring happens through the EG catalog child issue, never
  by editing the vendored text.
- `.github/ISSUE_TEMPLATE/` carries YAML frontmatter, which is not CommonMark;
  the mdformat gate excludes the same path.

Synthetic fixtures prove that each defect pattern is detected and the separated
pattern passes.
"""

import re
import subprocess
import unittest
from pathlib import Path

from markdown_it import MarkdownIt

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_HEADING = re.compile(r"^#{1,3} ([✅❌].*)$")
FENCE_MARKER = re.compile(r"^ {0,3}(`{3,}|~{3,})")
EXCLUDED_PREFIXES = (".github/ISSUE_TEMPLATE/", "rules/", ".agents/")

MERGED_FIXTURE = """# Rule

## Examples

### ✅ Good

````python
good_example()
```text
### ❌ Bad

```python
bad_example()
````
"""

SEPARATED_FIXTURE = """# Rule

## Examples

### ✅ Good

```python
good_example()
```

### ❌ Bad

```python
bad_example()
```
"""

NO_LANGUAGE_FIXTURE = "# Rule\n\n```\ncode\n```\n"
TILDE_FIXTURE = "# Rule\n\n~~~python\ncode\n~~~\n"
INDENTED_FIXTURE = "# Rule\n\n    indented code\n"
NESTED_FIXTURE = "# Rule\n\n```python\ncode\n```text\nmore\n```\n"


def markdown_files() -> list[Path]:
    """Return all git-tracked Markdown files outside the excluded trees.

    Returns:
        list[Path]: Absolute paths of the Markdown documents the fence style applies to.
    """
    result = subprocess.run(
        ["git", "ls-files", "*.md"], capture_output=True, text=True, cwd=REPOSITORY_ROOT, check=True
    )
    return [
        REPOSITORY_ROOT / name
        for name in result.stdout.split()
        if not name.startswith(EXCLUDED_PREFIXES)
    ]


def heading_texts(text: str) -> set[str]:
    """Return the rendered heading texts of a Markdown document.

    Args:
        text (str): Markdown document to parse with the CommonMark parser.

    Returns:
        set[str]: Heading contents without the leading hashes.
    """
    tokens = MarkdownIt("commonmark").parse(text)
    headings = set()
    for index, token in enumerate(tokens):
        if token.type == "heading_open" and index + 1 < len(tokens) and tokens[index + 1].type == "inline":
            headings.add(tokens[index + 1].content)
    return headings


def fence_defects(text: str) -> list[str]:
    """Return the fence-style defects of a Markdown document (EG-DOC-30).

    Detects, via the CommonMark parser: indented code blocks, tilde fences,
    fences without a language identifier, outer fences with four or more
    backticks, fence-like marker lines inside fence content, and example
    headings that a fence swallowed.

    Args:
        text (str): Markdown document to inspect.

    Returns:
        list[str]: One entry per defect, empty when the document is clean.
    """
    defects = []
    for token in MarkdownIt("commonmark").parse(text):
        if token.type == "code_block":
            defects.append("indented code block is forbidden; use a fenced code block")
        if token.type != "fence":
            continue
        if token.markup.startswith("~"):
            defects.append(f"tilde fence is forbidden; use backticks: {token.markup}")
        if not token.info.strip():
            defects.append(f"opening fence without a language identifier: {token.content[:40]!r}")
        if len(token.markup) >= 4:
            defects.append(f"outer fence {token.markup} merges example blocks")
        nested = [line for line in token.content.splitlines() if FENCE_MARKER.match(line)]
        if nested:
            defects.append(f"fence-like marker inside fence content: {nested[0]!r}")
    headings = heading_texts(text)
    for line in text.splitlines():
        match = EXAMPLE_HEADING.match(line)
        if match and match.group(1) not in headings:
            defects.append(f"example heading is swallowed by a fence: {line}")
    return defects


class MarkdownFenceStyleTests(unittest.TestCase):
    """Parse all Markdown documents and prove the fixtures distinguish the patterns."""

    def test_markdown_files_follow_the_fence_style(self) -> None:
        """Every tracked Markdown document outside the excluded trees follows the fence style."""
        for path in markdown_files():
            with self.subTest(file=path.name):
                self.assertEqual([], fence_defects(path.read_text(encoding="utf-8")))

    def test_merged_fence_fixture_is_detected(self) -> None:
        """The synthetic merged-fence fixture fails the contract."""
        self.assertTrue(fence_defects(MERGED_FIXTURE))

    def test_separated_fence_fixture_passes(self) -> None:
        """The synthetic separated-fence fixture passes the contract."""
        self.assertEqual([], fence_defects(SEPARATED_FIXTURE))

    def test_missing_language_fixture_is_detected(self) -> None:
        """A fence without a language identifier fails the contract."""
        self.assertTrue(fence_defects(NO_LANGUAGE_FIXTURE))

    def test_tilde_fence_fixture_is_detected(self) -> None:
        """A tilde fence fails the contract."""
        self.assertTrue(fence_defects(TILDE_FIXTURE))

    def test_indented_code_fixture_is_detected(self) -> None:
        """Indented code fails the contract."""
        self.assertTrue(fence_defects(INDENTED_FIXTURE))

    def test_nested_marker_fixture_is_detected(self) -> None:
        """A fence-like marker inside fence content fails the contract."""
        self.assertTrue(fence_defects(NESTED_FIXTURE))


if __name__ == "__main__":
    unittest.main()
