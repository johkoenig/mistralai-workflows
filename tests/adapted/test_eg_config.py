# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Tests for the shared .eg.yaml helpers (ADR-0003)."""

import tempfile
import unittest
from datetime import date
from pathlib import Path
from typing import Any

from tests import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import eg_config

REPO_ROOT = Path(__file__).resolve().parents[2]  # .github/workflows/tools/Test/<file>.py -> repository root
TODAY = date(2026, 12, 24)

VALID_YAML = """\
guidelines_version: 2.0.0-dev.0
guidelines_repository: https://github.com/johkoenig/engineering-guidelines
schema_version: 1
deviations:
  - rule: EG-DEV-20
    status: temporary
    reason: Synthetic example
    owner: example-owner
    approved_at: "2026-01-01"
    review_by: "2099-01-02"
"""

TEST_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["guidelines_version", "guidelines_repository", "schema_version", "deviations"],
    "properties": {
        "guidelines_version": {"type": "string"},
        "guidelines_repository": {"type": "string", "pattern": "^https://"},
        "schema_version": {"const": 1},
        "deviations": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["rule", "status", "reason", "owner", "approved_at", "review_by"],
                "properties": {
                    "rule": {"type": "string", "pattern": "^EG-(COD|DOC|DEV|SEC|LAW)-[0-9]{2}$"},
                    "status": {"enum": ["temporary", "standing", "open"]},
                    "reason": {"type": "string", "minLength": 1},
                    "owner": {"type": "string", "minLength": 1},
                    "approved_at": {"type": "string", "format": "date"},
                    "review_by": {"type": "string", "format": "date"},
                    "issue": {"type": "string"},
                    "paths": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    },
}


def make_root(tmp: Path, config_text: str | None) -> Path:
    """Create a minimal repository root with schema, rule, and optional .eg.yaml.

    Args:
        tmp (Path): Temporary directory to populate.
        config_text (str | None): YAML content for .eg.yaml, or None to omit the file.

    Returns:
        Path: The populated temporary repository root.
    """
    import json

    (tmp / "rules").mkdir()
    (tmp / "rules" / "EG-DEV-20.md").write_text("---\nid: EG-DEV-20\n---\n", encoding="utf-8")
    (tmp / "eg.schema.json").write_text(json.dumps(TEST_SCHEMA), encoding="utf-8")
    if config_text is not None:
        (tmp / ".eg.yaml").write_text(config_text, encoding="utf-8")
    return tmp


def valid_config() -> dict[str, Any]:
    """Return a configuration that passes schema and semantic validation.

    Returns:
        dict[str, Any]: Parsed content of VALID_YAML.
    """
    return eg_config.parse_config(VALID_YAML)


class ParseConfigTests(unittest.TestCase):
    """parse_config parses YAML mappings and rejects invalid input."""

    def test_valid_mapping(self) -> None:
        """A valid .eg.yaml document parses into a dict."""
        config = eg_config.parse_config(VALID_YAML)
        self.assertEqual(config["guidelines_version"], "2.0.0-dev.0")
        self.assertEqual(config["schema_version"], 1)
        self.assertEqual(len(config["deviations"]), 1)

    def test_invalid_yaml_raises(self) -> None:
        """Malformed YAML raises ConfigError."""
        with self.assertRaises(eg_config.ConfigError):
            eg_config.parse_config("guidelines_version: [unclosed")

    def test_non_mapping_root_raises(self) -> None:
        """A YAML list at the root raises ConfigError."""
        with self.assertRaises(eg_config.ConfigError):
            eg_config.parse_config("- just\n- a\n- list\n")


class LoadSchemaTests(unittest.TestCase):
    """load_schema reads eg.schema.json and reports missing files."""

    def test_loads_schema(self) -> None:
        """A schema file loads as a mapping."""
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp), None)
            schema = eg_config.load_schema(root)
            self.assertEqual(schema["properties"]["schema_version"]["const"], 1)

    def test_missing_schema_raises(self) -> None:
        """A missing schema file raises ConfigError."""
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(eg_config.ConfigError):
                eg_config.load_schema(Path(tmp))


class SchemaErrorsTests(unittest.TestCase):
    """schema_errors validates against eg.schema.json."""

    def setUp(self) -> None:
        """Load the test schema for all tests."""
        self.schema = TEST_SCHEMA

    def test_valid_config_passes(self) -> None:
        """A valid configuration produces no schema errors."""
        self.assertEqual(eg_config.schema_errors(valid_config(), self.schema), [])

    def test_empty_deviations_passes(self) -> None:
        """An empty deviations list is valid."""
        config = valid_config()
        config["deviations"] = []
        self.assertEqual(eg_config.schema_errors(config, self.schema), [])

    def test_missing_required_field_fails(self) -> None:
        """A missing required top-level field fails validation."""
        config = valid_config()
        del config["deviations"]
        errors = eg_config.schema_errors(config, self.schema)
        self.assertTrue(any("deviations" in error for error in errors))

    def test_additional_property_fails(self) -> None:
        """Undocumented top-level fields fail validation."""
        config = valid_config()
        config["extra"] = True
        errors = eg_config.schema_errors(config, self.schema)
        self.assertTrue(any("Additional properties" in error for error in errors))

    def test_invalid_status_fails(self) -> None:
        """A status outside the enum fails validation."""
        config = valid_config()
        config["deviations"][0]["status"] = "bogus"
        errors = eg_config.schema_errors(config, self.schema)
        self.assertTrue(any("bogus" in error for error in errors))

    def test_unquoted_yaml_date_fails(self) -> None:
        """An unquoted YAML date is a date value, not a string, and fails validation."""
        config = valid_config()
        config["deviations"][0]["approved_at"] = date(2026, 1, 1)
        errors = eg_config.schema_errors(config, self.schema)
        self.assertTrue(any("not of type 'string'" in error for error in errors))

    def test_invalid_rule_id_pattern_fails(self) -> None:
        """A rule ID outside the EG pattern fails validation."""
        config = valid_config()
        config["deviations"][0]["rule"] = "DEV-20"
        errors = eg_config.schema_errors(config, self.schema)
        self.assertTrue(errors)


class KnownRuleIdsTests(unittest.TestCase):
    """known_rule_ids collects IDs from rule frontmatter."""

    def test_collects_rule_ids(self) -> None:
        """Rule IDs are read from rules/EG-*.md frontmatter."""
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp), None)
            (root / "rules" / "EG-DOC-10.md").write_text("---\nid: EG-DOC-10\n---\n", encoding="utf-8")
            (root / "rules" / "README.md").write_text("# not a rule\n", encoding="utf-8")
            self.assertEqual(eg_config.known_rule_ids(root), {"EG-DEV-20", "EG-DOC-10"})


class SemanticErrorsTests(unittest.TestCase):
    """semantic_errors enforces known rules and date semantics."""

    def check(self, config: dict[str, Any], known: set[str] | None = None) -> list[str]:
        """Run semantic_errors with catalog defaults.

        Args:
            config (dict[str, Any]): Configuration to validate.
            known (set[str] | None): Known rule IDs, defaulting to EG-DEV-20.

        Returns:
            list[str]: Semantic validation errors.
        """
        return eg_config.semantic_errors(config, known or {"EG-DEV-20"}, TODAY)

    def test_valid_temporary_deviation_passes(self) -> None:
        """A matching, unexpired temporary deviation produces no errors."""
        self.assertEqual(self.check(valid_config()), [])

    def test_guidelines_version_is_authoritative(self) -> None:
        """The version in .eg.yaml needs no external match."""
        config = valid_config()
        config["guidelines_version"] = "1.0.0"
        self.assertEqual(self.check(config), [])

    def test_v_prefixed_version_passes(self) -> None:
        """A leading v in guidelines_version remains accepted."""
        config = valid_config()
        config["guidelines_version"] = "v2.0.0-dev.0"
        self.assertEqual(self.check(config), [])

    def test_unknown_rule_fails(self) -> None:
        """A deviation referencing an unknown rule ID fails."""
        config = valid_config()
        config["deviations"][0]["rule"] = "EG-DEV-99"
        errors = self.check(config)
        self.assertTrue(any("unknown rule ID" in error for error in errors))

    def test_unknown_rule_passes_without_vendored_catalog(self) -> None:
        """Skip the rule ID existence check without a vendored catalog (issue #306).

        The remaining semantic checks stay enforced.
        """
        config = valid_config()
        config["deviations"][0]["rule"] = "EG-DEV-99"
        self.assertEqual(eg_config.semantic_errors(config, set(), TODAY), [])
        config["deviations"][0]["status"] = "open"
        errors = eg_config.semantic_errors(config, set(), TODAY)
        self.assertTrue(any("not approved" in error for error in errors))

    def test_open_status_fails(self) -> None:
        """An open deviation keeps CI or review blocked and fails."""
        config = valid_config()
        config["deviations"][0]["status"] = "open"
        errors = self.check(config)
        self.assertTrue(any("not approved" in error for error in errors))

    def test_expired_temporary_fails(self) -> None:
        """A temporary deviation past review_by is expired."""
        config = valid_config()
        config["deviations"][0]["review_by"] = "2026-12-01"
        errors = self.check(config)
        self.assertTrue(any("expired" in error for error in errors))

    def test_overdue_standing_fails(self) -> None:
        """A standing deviation past review_by is overdue for review."""
        config = valid_config()
        config["deviations"][0]["status"] = "standing"
        config["deviations"][0]["review_by"] = "2026-12-01"
        errors = self.check(config)
        self.assertTrue(any("overdue for review" in error for error in errors))

    def test_review_before_approval_fails(self) -> None:
        """A review_by date before approved_at fails."""
        config = valid_config()
        config["deviations"][0]["review_by"] = "2025-01-01"
        errors = self.check(config)
        self.assertTrue(any("before approved_at" in error for error in errors))

    def test_invalid_date_fails(self) -> None:
        """A non-ISO date string fails with a quoted-date hint."""
        config = valid_config()
        config["deviations"][0]["approved_at"] = "01.01.2026"
        errors = self.check(config)
        self.assertTrue(any("quoted ISO date" in error for error in errors))

    def test_date_value_fails(self) -> None:
        """A YAML date value instead of a quoted string fails."""
        config = valid_config()
        config["deviations"][0]["review_by"] = date(2099, 1, 2)
        errors = self.check(config)
        self.assertTrue(any("quoted ISO date" in error for error in errors))

    def test_non_mapping_deviation_fails(self) -> None:
        """A deviation that is not a mapping fails."""
        config = valid_config()
        config["deviations"] = ["not-a-mapping"]
        errors = self.check(config)
        self.assertTrue(any("must be a mapping" in error for error in errors))

    def test_non_list_deviations_ignored(self) -> None:
        """A non-list deviations field yields no deviation errors (schema catches it)."""
        config = valid_config()
        config["deviations"] = {}
        self.assertEqual(self.check(config), [])


class ConfigErrorsTests(unittest.TestCase):
    """config_errors validates a complete repository root."""

    def test_missing_config_passes(self) -> None:
        """A repository without .eg.yaml is not forced to adopt the file."""
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp), None)
            self.assertEqual(eg_config.config_errors(root, TODAY), [])

    def test_valid_config_passes(self) -> None:
        """A valid .eg.yaml in a complete root produces no errors."""
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp), VALID_YAML)
            self.assertEqual(eg_config.config_errors(root, TODAY), [])

    def test_unknown_rule_fails(self) -> None:
        """An unknown rule ID in .eg.yaml is reported."""
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp), VALID_YAML.replace("EG-DEV-20", "EG-DEV-99"))
            errors = eg_config.config_errors(root, TODAY)
            self.assertTrue(any("unknown rule ID" in error for error in errors))

    def test_malformed_yaml_raises(self) -> None:
        """Malformed .eg.yaml raises ConfigError."""
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp), "guidelines_version: [unclosed")
            with self.assertRaises(eg_config.ConfigError):
                eg_config.config_errors(root, TODAY)


if __name__ == "__main__":
    unittest.main()
