# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors
"""Validate .eg.yaml against eg.schema.json and the semantic rules (ADR-0003).

The check loads the consumer-local .eg.yaml from the repository root, validates
it against the JSON Schema eg.schema.json, and applies the semantic checks of
ADR-0003: deviation rule IDs must exist in the catalog, open deviations keep CI
or review blocked, and
temporary or standing deviations must not be expired or overdue for review. A
missing .eg.yaml passes with a notice.

Usage:
    python3 .github/workflows/tools/check_eg_config.py
"""

import sys
from datetime import date
from pathlib import Path

import eg_config

REPO_ROOT = Path(__file__).resolve().parents[3]  # .github/workflows/tools/<file>.py -> repository root


def main() -> int:
    """Validate .eg.yaml in the repository root.

    Returns:
        int: 0 when valid or absent, 1 on validation errors, 2 on configuration errors.
    """
    try:
        errors = eg_config.config_errors(REPO_ROOT, date.today())
    except eg_config.ConfigError as error:
        print(f"ERROR: {error}")
        return 2
    if not (REPO_ROOT / eg_config.CONFIG_FILE).is_file():
        print(f"INFO: no {eg_config.CONFIG_FILE} found; nothing to validate (ADR-0003).")
        return 0
    for message in errors:
        print(f"ERROR: {message}")
    if errors:
        return 1
    print("EG config valid (ADR-0003).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
