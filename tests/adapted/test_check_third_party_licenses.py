# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for .github/workflows/tools/check_third_party_licenses.py (EG-LAW-21)."""

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import check_third_party_licenses as tpl

UV_LOCK_SAMPLE = """version = 1

[[package]]
name = "anyio"
version = "4.16.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "cli"
version = "0.1.0"
source = { editable = "." }

[[package]]
name = "workflows-app"
version = "0.1.0"
source = { virtual = "." }
"""

BUN_LOCK_SAMPLE = """{
  "lockfileVersion": 2,
  "packages": {
    "@clack/core": ["@clack/core@1.4.3", "", {}, "sha512-AAAA"],
    "undici-types": ["undici-types@8.12.4", "", {}, "sha512-BBBB"],
    "@types/node/undici-types": ["undici-types@8.9.0", "", {}, "sha512-CCCC"],
    "minimatch/brace-expansion": ["brace-expansion@5.0.12", "", {}, "sha512-DDDD"],
  },
}
"""

LICENSES_SAMPLE = """# Third-party licenses

- **MIT**: anyio, @clack/core, undici-types, brace-expansion

```text
wildcard: opentelemetry-*
```
"""


class DeclaredDependenciesTests(unittest.TestCase):
    """Requirements parsing extracts package names."""

    def test_pinned_names_extracted(self) -> None:
        text = "# comment\n\nmdformat==1.0.0\ncoverage==7.18.0\n"
        self.assertEqual(["mdformat", "coverage"], tpl.declared_dependencies(text))

    def test_extras_and_markers_stripped(self) -> None:
        text = "package[extra]==1.0 ; python_version > '3'\n"
        self.assertEqual(["package"], tpl.declared_dependencies(text))

    def test_empty_and_comments_ignored(self) -> None:
        self.assertEqual([], tpl.declared_dependencies("# only a comment\n\n"))


class LicenseErrorsTests(unittest.TestCase):
    """Dependency names must appear in the licenses document."""

    def test_listed_dependency_passes(self) -> None:
        text = "| [mdformat](https://pypi.org/project/mdformat/) | formatter | MIT |\n"
        self.assertEqual([], tpl.license_errors(["mdformat"], text))

    def test_missing_dependency_fails(self) -> None:
        errors = tpl.license_errors(["coverage"], "| mdformat | MIT |\n")
        self.assertTrue(any("coverage" in error for error in errors))

    def test_substring_does_not_count(self) -> None:
        """mdformat-gfm listed does not satisfy a mdformat requirement."""
        text = "| [mdformat-gfm](https://pypi.org/project/mdformat-gfm/) | plugin | MIT |\n"
        errors = tpl.license_errors(["mdformat"], text)
        self.assertTrue(any("mdformat" in error for error in errors))

    def test_case_insensitive(self) -> None:
        text = "| [Markdown-it-py](https://example.com) | parser | MIT |\n"
        self.assertEqual([], tpl.license_errors(["markdown-it-py"], text))


class UvLockDependenciesTests(unittest.TestCase):
    """uv.lock parsing returns third-party packages and excludes local members."""

    def test_registry_packages_are_returned(self) -> None:
        self.assertEqual(["anyio"], tpl.uv_lock_dependencies(UV_LOCK_SAMPLE))

    def test_local_workspace_members_are_excluded(self) -> None:
        """Editable and virtual sources are first-party code, not third-party."""
        names = tpl.uv_lock_dependencies(UV_LOCK_SAMPLE)
        self.assertNotIn("cli", names)
        self.assertNotIn("workflows-app", names)

    def test_package_without_source_is_kept_fail_closed(self) -> None:
        text = '[[package]]\nname = "orphan"\nversion = "1.0"\n'
        self.assertEqual(["orphan"], tpl.uv_lock_dependencies(text))


class BunLockDependenciesTests(unittest.TestCase):
    """bun.lock parsing resolves real package names from the packages map."""

    def test_names_come_from_resolved_specs(self) -> None:
        names = tpl.bun_lock_dependencies(BUN_LOCK_SAMPLE)
        self.assertEqual(["@clack/core", "brace-expansion", "undici-types"], names)

    def test_disambiguated_keys_resolve_to_real_name(self) -> None:
        """@types/node/undici-types is the package undici-types, not a subpath."""
        names = tpl.bun_lock_dependencies(BUN_LOCK_SAMPLE)
        self.assertEqual(1, names.count("undici-types"))

    def test_trailing_commas_are_tolerated(self) -> None:
        """bun.lock is JSONC; a strict JSON parser would fail on the sample."""
        self.assertIn("@clack/core", tpl.bun_lock_dependencies(BUN_LOCK_SAMPLE))

    def test_unparseable_lockfile_raises(self) -> None:
        with self.assertRaises(ValueError):
            tpl.bun_lock_dependencies("{ not json")

    def test_missing_packages_map_returns_empty(self) -> None:
        self.assertEqual([], tpl.bun_lock_dependencies('{"lockfileVersion": 2}'))


class ProseHaystackTests(unittest.TestCase):
    """Fenced code blocks are excluded from the word-boundary haystack."""

    def test_fenced_content_is_removed(self) -> None:
        haystack = tpl.prose_haystack(LICENSES_SAMPLE)
        self.assertNotIn("opentelemetry", haystack)
        self.assertIn("anyio", haystack)

    def test_unclosed_fence_removes_the_rest(self) -> None:
        haystack = tpl.prose_haystack("prose\n```\nfenced\n")
        self.assertEqual("prose", haystack)


class WildcardPatternsTests(unittest.TestCase):
    """Wildcard groups are machine-read from the licenses document."""

    def test_patterns_are_extracted(self) -> None:
        self.assertEqual(["opentelemetry-*"], tpl.wildcard_patterns(LICENSES_SAMPLE))

    def test_blank_pattern_is_ignored(self) -> None:
        self.assertEqual([], tpl.wildcard_patterns("wildcard:\n"))


class IsListedTests(unittest.TestCase):
    """A package is covered by prose mention or a documented wildcard."""

    def test_prose_mention_passes(self) -> None:
        haystack = tpl.prose_haystack(LICENSES_SAMPLE)
        self.assertTrue(tpl.is_listed("anyio", haystack, []))

    def test_wildcard_group_passes(self) -> None:
        haystack = tpl.prose_haystack(LICENSES_SAMPLE)
        patterns = tpl.wildcard_patterns(LICENSES_SAMPLE)
        self.assertTrue(tpl.is_listed("opentelemetry-api", haystack, patterns))

    def test_wildcard_match_is_case_insensitive(self) -> None:
        self.assertTrue(tpl.is_listed("OpenTelemetry-Api", "", ["opentelemetry-*"]))

    def test_fenced_pattern_does_not_satisfy_prose_match(self) -> None:
        """The machine-readable pattern must not accidentally cover a name."""
        haystack = tpl.prose_haystack(LICENSES_SAMPLE)
        self.assertFalse(tpl.is_listed("opentelemetry-api", haystack, []))

    def test_unlisted_name_fails(self) -> None:
        haystack = tpl.prose_haystack(LICENSES_SAMPLE)
        self.assertFalse(tpl.is_listed("charset-normalizer", haystack, []))


class LockfileErrorsTests(unittest.TestCase):
    """Lockfile packages must be listed directly or via a wildcard group."""

    def test_listed_package_passes(self) -> None:
        self.assertEqual([], tpl.lockfile_errors(["anyio"], LICENSES_SAMPLE, "uv.lock"))

    def test_wildcard_covered_package_passes(self) -> None:
        self.assertEqual([], tpl.lockfile_errors(["opentelemetry-sdk"], LICENSES_SAMPLE, "uv.lock"))

    def test_missing_package_fails_with_origin(self) -> None:
        errors = tpl.lockfile_errors(["nexus-rpc"], LICENSES_SAMPLE, "uv.lock")
        self.assertTrue(any("nexus-rpc" in error and "uv.lock" in error for error in errors))


class MainTests(unittest.TestCase):
    """The CLI scans requirements files and lockfiles against the licenses document."""

    def test_git_failure_returns_2(self) -> None:
        with patch("subprocess.run") as run:
            run.return_value.returncode = 1
            run.return_value.stderr = "boom"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(2, tpl.main())

    def test_no_manifest_files_skips(self) -> None:
        with patch("subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = ""
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(0, tpl.main())
            self.assertIn("SKIP", output.getvalue())

    def run_main_in(self, files: dict[str, str], tracked: str) -> tuple[int, str]:
        """Run main() against a synthetic repository in a temporary directory.

        Args:
            files (dict[str, str]): File name to content for the synthetic repository.
            tracked (str): stdout of the mocked `git ls-files` call.

        Returns:
            tuple[int, str]: Exit code of main() and its captured stdout.
        """
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name, content in files.items():
                (root / name).write_text(content, encoding="utf-8")
            with patch.object(tpl, "REPO_ROOT", root), patch("subprocess.run") as run:
                run.return_value.returncode = 0
                run.return_value.stdout = tracked
                output = io.StringIO()
                with redirect_stdout(output):
                    code = tpl.main()
            return code, output.getvalue()

    def test_negative_control_synthetic_lock_entry_fails(self) -> None:
        """LI-02: a lock entry missing from the inventory fails the gate."""
        files = {
            "uv.lock": UV_LOCK_SAMPLE + '\n[[package]]\nname = "synthetic-missing"\nversion = "1.0"\nsource = { registry = "https://pypi.org/simple" }\n',
            tpl.LICENSES_FILE: LICENSES_SAMPLE,
        }
        code, output = self.run_main_in(files, "uv.lock\n")
        self.assertEqual(1, code)
        self.assertIn("synthetic-missing", output)

    def test_positive_control_listed_lock_entry_passes(self) -> None:
        files = {"uv.lock": UV_LOCK_SAMPLE, tpl.LICENSES_FILE: LICENSES_SAMPLE}
        code, _ = self.run_main_in(files, "uv.lock\n")
        self.assertEqual(0, code)

    def test_bun_lock_negative_control_fails(self) -> None:
        files = {
            "bun.lock": BUN_LOCK_SAMPLE,
            tpl.LICENSES_FILE: "# Third-party licenses\n\n- **MIT**: @clack/core\n",
        }
        code, output = self.run_main_in(files, "bun.lock\n")
        self.assertEqual(1, code)
        self.assertIn("undici-types", output)

    def test_bun_lock_wildcard_control_passes(self) -> None:
        """Packages covered only by a documented wildcard group pass the gate."""
        doc = "# Third-party licenses\n\n- **MIT**: @clack/core\n\n```text\nwildcard: undici-*\nwildcard: brace-*\n```\n"
        files = {"bun.lock": BUN_LOCK_SAMPLE, tpl.LICENSES_FILE: doc}
        code, _ = self.run_main_in(files, "bun.lock\n")
        self.assertEqual(0, code)

    def test_unparseable_bun_lock_fails(self) -> None:
        files = {"bun.lock": "{ not json", tpl.LICENSES_FILE: LICENSES_SAMPLE}
        code, output = self.run_main_in(files, "bun.lock\n")
        self.assertEqual(1, code)
        self.assertIn("cannot parse", output)

    def test_missing_licenses_file_fails(self) -> None:
        files = {"uv.lock": UV_LOCK_SAMPLE}
        code, _ = self.run_main_in(files, "uv.lock\n")
        self.assertEqual(1, code)


class RepositoryTests(unittest.TestCase):
    """The real repository lists all its declared and locked dependencies (EG-LAW-21)."""

    def test_repository_dependencies_are_listed(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            code = tpl.main()
        self.assertEqual(code, 0, output.getvalue())


if __name__ == "__main__":
    unittest.main()
