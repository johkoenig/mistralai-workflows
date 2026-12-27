# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors
"""Shared .eg.yaml configuration helpers (ADR-0003).

Loads the consumer-local .eg.yaml file, validates it against the JSON Schema
eg.schema.json, and applies the semantic checks: deviation rule IDs must exist
in the rule catalog, open deviations keep CI or review blocked, and temporary
or standing deviations must not be expired or overdue for review. The pinned
version in guidelines_version is authoritative and needs no external match.

Repo adaptation (documented deviation from the EG 1:1 script, owner instruction
in consuming-repo issue #306): the rule catalog is not vendored under rules/
anymore; the consumer links to the upstream repository instead. Without a local
catalog the rule ID existence check is skipped, while all other semantic
checks (status, dates, expiry) remain enforced.
"""

import json
import re
from datetime import date
from pathlib import Path
from typing import Any, cast

import jsonschema
import yaml

CONFIG_FILE = ".eg.yaml"
SCHEMA_FILE = "eg.schema.json"
ID_FIELD = re.compile(r"^id:\s*(EG-[A-Z]+-\d+)\s*$", re.M)


class ConfigError(Exception):
    """Raised when .eg.yaml or eg.schema.json cannot be parsed."""


def parse_config(text: str) -> dict[str, Any]:
    """Parse .eg.yaml content into a configuration mapping.

    Args:
        text (str): Raw YAML content of .eg.yaml.

    Returns:
        dict[str, Any]: Parsed configuration mapping.

    Raises:
        ConfigError: When the YAML is invalid or the root is not a mapping.
    """
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ConfigError(f"invalid YAML: {error}") from error
    if not isinstance(data, dict):
        raise ConfigError(f"{CONFIG_FILE} root must be a mapping")
    return cast(dict[str, Any], data)


def load_schema(root: Path) -> dict[str, Any]:
    """Load the JSON Schema eg.schema.json from the repository root.

    Args:
        root (Path): Repository root directory containing eg.schema.json.

    Returns:
        dict[str, Any]: Parsed JSON Schema.

    Raises:
        ConfigError: When the schema file is missing or invalid JSON.
    """
    try:
        return cast(dict[str, Any], json.loads((root / SCHEMA_FILE).read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError) as error:
        raise ConfigError(f"cannot load {SCHEMA_FILE}: {error}") from error


def schema_errors(config: dict[str, Any], schema: dict[str, Any]) -> list[str]:
    """Return JSON Schema validation errors for a configuration.

    Args:
        config (dict[str, Any]): Parsed .eg.yaml configuration.
        schema (dict[str, Any]): JSON Schema to validate against.

    Returns:
        list[str]: One error per schema violation, empty when the configuration is valid.
    """
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = []
    for error in sorted(validator.iter_errors(config), key=lambda item: list(item.absolute_path)):
        location = "/".join(str(part) for part in error.absolute_path) or "<root>"
        errors.append(f"{location}: {error.message}")
    return errors


def known_rule_ids(root: Path) -> set[str]:
    """Collect the rule IDs declared in the frontmatter of rules/EG-*.md.

    Args:
        root (Path): Repository root directory containing rules/.

    Returns:
        set[str]: Rule IDs found in the rule catalog, or an empty set when the
            catalog is not vendored (see the module docstring repo adaptation).
    """
    ids = set()
    for path in sorted((root / "rules").glob("EG-*.md")):
        match = ID_FIELD.search(path.read_text(encoding="utf-8"))
        if match:
            ids.add(match.group(1))
    return ids


def _parse_date(value: Any) -> date | None:
    """Parse a quoted ISO calendar date, returning None when invalid.

    Args:
        value (Any): Value of approved_at or review_by; YAML date values and
            non-string values are rejected because the schema requires strings.

    Returns:
        date | None: Parsed date, or None when the value is not an ISO date string.
    """
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def semantic_errors(config: dict[str, Any], known_rules: set[str], today: date) -> list[str]:
    """Return semantic validation errors beyond the JSON Schema (ADR-0003).

    Args:
        config (dict[str, Any]): Parsed .eg.yaml configuration.
        known_rules (set[str]): Rule IDs present in the rule catalog.
        today (date): Current date used for expiry and review checks.

    Returns:
        list[str]: One error per semantic violation, empty when valid.
    """
    errors: list[str] = []
    deviations = config.get("deviations")
    if not isinstance(deviations, list):
        return errors
    for index, deviation in enumerate(deviations):
        label = f"deviations[{index}]"
        if not isinstance(deviation, dict):
            errors.append(f"{label}: must be a mapping")
            continue
        rule = deviation.get("rule")
        # Repo adaptation (issue #306): without a vendored catalog (empty
        # known_rules) the rule ID existence check is skipped; every other
        # semantic check below remains enforced.
        if known_rules and (not isinstance(rule, str) or rule not in known_rules):
            errors.append(f"{label}: unknown rule ID {rule!r}")
        status = deviation.get("status")
        if status == "open":
            errors.append(f"{label}: status 'open' is not approved and keeps CI or review blocked (ADR-0003)")
        approved = _parse_date(deviation.get("approved_at"))
        review = _parse_date(deviation.get("review_by"))
        if approved is None:
            errors.append(f"{label}: approved_at must be a quoted ISO date (YYYY-MM-DD)")
        if review is None:
            errors.append(f"{label}: review_by must be a quoted ISO date (YYYY-MM-DD)")
        if approved is not None and review is not None:
            if review < approved:
                errors.append(f"{label}: review_by {review} is before approved_at {approved}")
            elif status in {"temporary", "standing"} and review < today:
                state = "expired" if status == "temporary" else "overdue for review"
                errors.append(f"{label}: {status} deviation {state} (review_by {review} before {today})")
    return errors


def config_errors(root: Path, today: date) -> list[str]:
    """Validate the repository's .eg.yaml and return all errors.

    A missing .eg.yaml is not an error: repositories without deviations are not
    forced to adopt the file.

    Args:
        root (Path): Repository root directory.
        today (date): Current date used for expiry and review checks.

    Returns:
        list[str]: One error per violation, empty when the configuration is valid or absent.
    """
    config_path = root / CONFIG_FILE
    if not config_path.is_file():
        return []
    config = parse_config(config_path.read_text(encoding="utf-8"))
    errors = schema_errors(config, load_schema(root))
    errors.extend(semantic_errors(config, known_rule_ids(root), today))
    return errors
