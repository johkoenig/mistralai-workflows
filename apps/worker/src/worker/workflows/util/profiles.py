# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Generic ``PREFIX__<PROFILE>__<KEY>`` environment-variable profile resolution.

Shared by every profile-based area (``email`` today): a profile is
a named group of environment variables of the form ``<PREFIX>__<PROFILE>__<KEY>``
(e.g. ``EMAIL__STATUS__SMTP_HOST``). Profile names are uppercase words joined by
single underscores; keys likewise, so the variable splits unambiguously on the
double underscores. Blank values count as unset (same rule as the ``env`` package).
"""

from __future__ import annotations

import re
from collections.abc import Mapping

# <PREFIX>__<PROFILE>__<KEY> with single-underscore words; split on "__" is unambiguous
PROFILE_ENV_VAR = re.compile(
    r"^(?P<prefix>[A-Z][A-Z0-9]*)__(?P<name>[A-Z0-9]+(?:_[A-Z0-9]+)*)__(?P<key>[A-Z][A-Z0-9_]*)$"
)


def profile_env_name(prefix: str, profile: str, key: str) -> str:
    """Builds the env var name of one profile key.

    Args:
        prefix (str): Area prefix (e.g. ``EMAIL``).
        profile (str): Profile name (lowercase; uppercased into the variable name).
        key (str): Setting key (e.g. ``SMTP_HOST``).

    Returns:
        str: The env var name ``<PREFIX>__<PROFILE>__<KEY>``.
    """
    return f"{prefix}__{profile.upper()}__{key}"


def split_profile_env_var(var: str) -> tuple[str, str, str] | None:
    """Splits an env var name into (prefix, profile, key).

    Args:
        var (str): The environment variable name.

    Returns:
        tuple[str, str, str] | None: Tuple (prefix, profile, key), or None when the name does not follow the
        ``<PREFIX>__<PROFILE>__<KEY>`` shape.
    """
    match = PROFILE_ENV_VAR.match(var)
    if match is None:
        return None
    return match.group("prefix"), match.group("name"), match.group("key")


def collect_profiles(
    prefix: str, environ: Mapping[str, str]
) -> dict[str, dict[str, str]]:
    """Collects every profile of one area prefix from an env mapping.

    Args:
        prefix (str): Area prefix (e.g. ``EMAIL``); only ``<PREFIX>__...`` vars match.
        environ (Mapping[str, str]): The environment mapping to scan (``os.environ`` on the host).

    Returns:
        dict[str, dict[str, str]]: Dict profile name (lowercased) -> {key: value}; blank values are skipped
        (treated as unset, same rule as the ``env`` package).
    """
    collected: dict[str, dict[str, str]] = {}
    for var, value in environ.items():
        parts = split_profile_env_var(var)
        if parts is None or parts[0] != prefix or not value.strip():
            continue
        _prefix, name, key = parts
        collected.setdefault(name.lower(), {})[key] = value
    return collected
