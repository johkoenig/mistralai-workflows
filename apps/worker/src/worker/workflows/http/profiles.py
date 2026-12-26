# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""HTTP auth profiles: profile-scoped, server-side credentials for http-request.

An auth profile is a named group of ``HTTP__<PROFILE>__<KEY>`` environment variables
(the generic ``<PREFIX>__<PROFILE>__<KEY>`` resolution lives in
``worker.workflows.util.profiles``; this module holds the HTTP-specific registry).
The URL stays part of every request; credentials are bound to the parsed request
origin (scheme, host and effective port) via ``ALLOWED_ORIGINS``. Legacy
``ALLOWED_HOSTS`` entries remain supported as HTTPS origins on port 443.

This module is pure: it never reads ``os.environ`` itself and never handles credential
values in errors or logs. A malformed profile disables that profile (fail-closed).
"""

from __future__ import annotations

import os
import re
import urllib.parse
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
)

# hostname or IPv4 literal, lowercased; no wildcards, no whitespace, no port
_HOST_PATTERN = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")

Origin = tuple[str, str, int]


class HttpProfileError(ValueError):
    """Invalid auth profile configuration; the message never contains credential values."""


@dataclass(frozen=True)
class HttpAuthProfile:
    """One fully validated HTTP auth profile; credentials are server-side only.

    Attributes:
        name (str): Profile name (from ``HTTP__<name>__...``).
        scheme (str): Auth scheme (``basic`` in the first iteration).
        username (str): Username (workspace secret; never logged).
        password (str): Password (workspace secret; never logged).
        allowed_origins (frozenset[Origin]): Normalized ``(scheme, host, effective
            port)`` tuples this profile may be used with (mandatory, fail-closed).
    """

    name: str
    scheme: str
    username: str
    password: str
    allowed_origins: frozenset[Origin]


def url_origin(url: str) -> Origin:
    """Parse a URL into its scheme, lowercase host and effective port.

    Args:
        url (str): The absolute URL to parse.

    Returns:
        Origin: The normalized ``(scheme, host, effective port)`` tuple. HTTP
        defaults to port 80 and HTTPS to port 443; other schemes use port 0.

    Raises:
        ValueError: When the URL contains an invalid port.
    """
    parts = urllib.parse.urlsplit(url)
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("URL has an invalid port") from exc
    default = {"http": 80, "https": 443}.get(parts.scheme.lower(), 0)
    return (
        parts.scheme.lower(),
        (parts.hostname or "").lower(),
        port if port is not None else default,
    )


def format_origin(origin: Origin) -> str:
    """Format a normalized origin without path, query, fragment or userinfo.

    Args:
        origin (Origin): The ``(scheme, host, effective port)`` tuple to format.

    Returns:
        str: A credential-free ``scheme://host:port`` representation.
    """
    scheme, host, port = origin
    if ":" in host:
        host = f"[{host}]"
    return f"{scheme}://{host}:{port}"


def parse_allowed_hosts(raw: str) -> frozenset[str]:
    """Parses the legacy ALLOWED_HOSTS allowlist into a normalized host set.

    Args:
        raw (str): The raw ``HTTP__<PROFILE>__ALLOWED_HOSTS`` value (list-separated:
            comma, semicolon or whitespace).

    Returns:
        frozenset[str]: The lowercased, validated hostnames as a frozenset.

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


def parse_allowed_origins(raw: str) -> frozenset[Origin]:
    """Parse absolute HTTP(S) origins into normalized origin tuples.

    Args:
        raw (str): The raw ``HTTP__<PROFILE>__ALLOWED_ORIGINS`` value (list-separated:
            comma, semicolon or whitespace). Every entry needs a scheme and host;
            paths other than `/`, query strings, fragments and userinfo are rejected.

    Returns:
        frozenset[Origin]: The normalized origins; an empty input returns an empty
        frozenset.

    Raises:
        HttpProfileError: When an entry is malformed. Messages identify only the
            entry position, never its value.
    """
    origins: set[Origin] = set()
    for position, entry in enumerate(parse_env_list(raw), start=1):
        try:
            parts = urllib.parse.urlsplit(entry)
            origin = url_origin(entry)
        except ValueError as exc:
            raise HttpProfileError(
                f"malformed allowed origin entry at position {position}"
            ) from exc
        host = (parts.hostname or "").lower()
        if (
            parts.scheme.lower() not in ("http", "https")
            or not host
            or not _HOST_PATTERN.match(host)
            or ".." in host
            or parts.username is not None
            or parts.password is not None
            or parts.path not in ("", "/")
            or parts.query
            or parts.fragment
        ):
            raise HttpProfileError(
                f"malformed allowed origin entry at position {position}"
            )
        origins.add(origin)
    return frozenset(origins)


def build_profile(name: str, values: Mapping[str, str]) -> HttpAuthProfile:
    """Validates one collected profile into an :class:`HttpAuthProfile` (fail-closed).

    Args:
        name (str): Profile name.
        values (Mapping[str, str]): The profile's ``<KEY> -> value`` mapping (env
            values, never logged).

    Returns:
        HttpAuthProfile: The validated profile.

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

    allowed = parse_allowed_origins(values.get("ALLOWED_ORIGINS", ""))
    if values.get("ALLOWED_HOSTS", "").strip():
        allowed |= frozenset(
            ("https", host, 443)
            for host in parse_allowed_hosts(values["ALLOWED_HOSTS"])
        )
    if not allowed:
        names = " or ".join(
            f"{HTTP_ENV_PREFIX}__{name.upper()}__{key}"
            for key in ("ALLOWED_ORIGINS", "ALLOWED_HOSTS")
        )
        raise HttpProfileError(f"profile {name!r} is incomplete, missing: {names}")

    return HttpAuthProfile(
        name=name,
        scheme=scheme,
        username=values["USERNAME"].strip(),
        password=values["PASSWORD"],
        allowed_origins=allowed,
    )


def validate_http_profiles(
    collected: Mapping[str, Mapping[str, str]],
) -> tuple[dict[str, HttpAuthProfile], dict[str, str]]:
    """Validates every collected profile; malformed ones are disabled, not fatal.

    Args:
        collected (Mapping[str, Mapping[str, str]]): Profile name -> {key: value},
            as from ``worker.workflows.util.profiles.collect_profiles``.

    Returns:
        tuple[dict[str, HttpAuthProfile], dict[str, str]]: Tuple (valid profiles by
        name, disabled profiles with their reason).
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
        environ (Mapping[str, str] | None): The environment mapping to scan;
            defaults to ``os.environ``.

    Returns:
        tuple[dict[str, HttpAuthProfile], dict[str, str]]: Tuple (valid profiles by
        name, disabled profiles with their reason).
    """
    source = os.environ if environ is None else environ
    return validate_http_profiles(collect_profiles(HTTP_ENV_PREFIX, source))
