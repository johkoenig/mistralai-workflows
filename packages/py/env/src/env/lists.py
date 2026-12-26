# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Shared parsing for environment variables that carry lists.

One convention applies to every list-shaped environment variable in this
repository: entries are separated by comma, semicolon or whitespace (spaces,
tabs, newlines), each entry is stripped, and empty entries are dropped.
Callers normalize case and deduplicate where it matters.
"""

from __future__ import annotations

import re

_LIST_SEPARATOR = re.compile(r"[;,\s]+")


def parse_env_list(raw: str) -> tuple[str, ...]:
    """Parses a list-shaped environment variable value into its entries.

    Args:
        raw (str): The raw environment variable value.

    Returns:
        tuple[str, ...]: The stripped, non-empty entries in the given order.
    """
    return tuple(
        entry
        for entry in (item.strip() for item in _LIST_SEPARATOR.split(raw))
        if entry
    )
