# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""HTTP auth profiles: profile-scoped, server-side credentials for http-request.

An auth profile is a named group of ``HTTP__<PROFILE>__<KEY>`` environment variables
(the generic ``<PREFIX>__<PROFILE>__<KEY>`` resolution lives in
``worker.workflows.util.profiles``; this module holds the HTTP-specific registry).
The URL stays part of every request; the credentials stay host-bound via the
mandatory per-profile ``ALLOWED_HOSTS`` allowlist, so a profile is never sent to
an unrelated host (the security property of the former origin mapping, issue #161).

This module is pure: it never reads ``os.environ`` itself and never handles credential
values in errors or logs. A malformed profile disables that profile (fail-closed).
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

from mistralai import workflows

from worker.workflows.util.profiles import collect_profiles

# The env package does filesystem work at import time (root .env discovery), which the
# workflow sandbox forbids; it is first-party and side-effect-safe for workflow code,
# so its list parser is imported as a passthrough module.
with workflows.workflow.unsafe.imports_passed_through():
    from env.lists import parse_env_list

HTTP_ENV_PREFIX = "HTTP"

# auth schemes of the first iteration; bearer/form may follow later
ALLOWED_AUTH_SCHEMES = ("basic",)

# keys every enabled profile must set (HTTP__<PROFILE>__<KEY>)
REQUIRED_KEYS = (
    "SCHEME",
    "USERNAME",
    "PASSWORD",
    "ALLOWED_HOSTS",
)

# hostname or IPv4 literal, lowercased; no wildcards, no whitespace, no port
_HOST_PATTERN = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")


class HttpProfileError(ValueError):
    """Invalid auth profile configuration; the message never contains credential values."""


@dataclass(frozen=True)
class HttpAuthProfile:
    """One fully validated HTTP auth profile; credentials are server-side only.

    Attributes:
        name: Profile name (from ``HTTP__<name>__...``).
        scheme: Auth scheme (``basic`` in the first iteration).
        username: Username (workspace secret; never logged).
        password: Password (workspace secret; never logged).
        allowed_hosts: Lowercased hostnames this profile may be used with
            (mandatory, fail-closed).
    """

    name: str
    scheme: str
    username: str
    password: str
    allowed_hosts: frozenset[str]


def parse_allowed_hosts(raw: str) -> frozenset[str]:
    """Parses the ALLOWED_HOSTS allowlist into a normalized host set.

    Args:
        raw: The raw ``HTTP__<PROFILE>__ALLOWED_HOSTS`` value (list-separated:
            comma, semicolon or whitespace).

    Returns:
        The lowercased, validated hostnames as a frozenset.

    Raises:
        HttpProfileError: When any entry is malformed or the list is empty.
    """
    hosts: set[str] = set()
    for entry in parse_env_list(raw):
        host = entry.lower()
        if not _HOST_PATTERN.match(host) or ".." in host:
            raise HttpProfileError(f"malformed allowed host entry: {entry!r}")
        hosts.add(host)
    if not hosts:
        raise HttpProfileError("allowed hosts list is empty")
    return frozenset(hosts)


def host_allowed(allowed_hosts: frozenset[str], host: str) -> bool:
    """Whether one URL host is in the profile's allowlist.

    Args:
        allowed_hosts: Normalized hosts from :func:`parse_allowed_hosts`.
        host: The URL hostname (lowercased by the caller).

    Returns:
        True when the host is explicitly allowed.
    """
    return host.strip().lower() in allowed_hosts


def build_profile(name: str, values: Mapping[str, str]) -> HttpAuthProfile:
    """Validates one collected profile into an :class:`HttpAuthProfile` (fail-closed).

    Args:
        name: Profile name.
        values: The profile's ``<KEY> -> value`` mapping (env values, never logged).

    Returns:
        The validated profile.

    Raises:
        HttpProfileError: When a required key is missing/blank or a value is
            malformed; the message names keys and profiles, never values.
    """
    missing = [key for key in REQUIRED_KEYS if not values.get(key, "").strip()]
    if missing:
        names = ", ".join(
            f"{HTTP_ENV_PREFIX}__{name.upper()}__{key}" for key in missing
        )
        raise HttpProfileError(f"profile {name!r} is incomplete, missing: {names}")

    scheme = values["SCHEME"].strip().lower()
    if scheme not in ALLOWED_AUTH_SCHEMES:
        raise HttpProfileError(
            f"profile {name!r}: SCHEME must be one of {ALLOWED_AUTH_SCHEMES}, "
            f"got {scheme!r}"
        )

    allowed = parse_allowed_hosts(values["ALLOWED_HOSTS"])

    return HttpAuthProfile(
        name=name,
        scheme=scheme,
        username=values["USERNAME"].strip(),
        password=values["PASSWORD"],
        allowed_hosts=allowed,
    )


def validate_http_profiles(
    collected: Mapping[str, Mapping[str, str]],
) -> tuple[dict[str, HttpAuthProfile], dict[str, str]]:
    """Validates every collected profile; malformed ones are disabled, not fatal.

    Args:
        collected: Profile name -> {key: value}, as from
            ``worker.workflows.util.profiles.collect_profiles``.

    Returns:
        Tuple (valid profiles by name, disabled profiles with their reason).
    """
    valid: dict[str, HttpAuthProfile] = {}
    disabled: dict[str, str] = {}
    for name in sorted(collected):
        try:
            valid[name] = build_profile(name, collected[name])
        except HttpProfileError as exc:
            disabled[name] = str(exc)
    return valid, disabled


def load_http_profiles(
    environ: Mapping[str, str] | None = None,
) -> tuple[dict[str, HttpAuthProfile], dict[str, str]]:
    """Collects and validates all ``HTTP__<PROFILE>__*`` profiles (fail-closed).

    Args:
        environ: The environment mapping to scan; defaults to ``os.environ``.

    Returns:
        Tuple (valid profiles by name, disabled profiles with their reason).
    """
    source = os.environ if environ is None else environ
    return validate_http_profiles(collect_profiles(HTTP_ENV_PREFIX, source))
