# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Email mail profiles: profile-scoped, server-side SMTP configuration.

A mail profile is a named group of ``EMAIL__<PROFILE>__<KEY>`` environment variables
(the generic ``<PREFIX>__<PROFILE>__<KEY>`` resolution lives in
``worker.workflows.util.profiles``; this module holds the email-specific registry).
Everything that steers a mail lives in the profile on the server - sender, reply-to,
allowed recipients, subject prefix, caps - so the AI can never invent a recipient,
sender or prefix, only select within server-defined circles.

This module is pure: it never reads ``os.environ`` itself and never handles credential
values in errors or logs. A malformed profile disables that profile (fail-closed).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from email.utils import parseaddr

from env.lists import parse_env_list

EMAIL_ENV_PREFIX = "EMAIL"

SMTP_SECURITY_STARTTLS = "starttls"
SMTP_SECURITY_SSL = "ssl"
ALLOWED_SMTP_SECURITY = (SMTP_SECURITY_STARTTLS, SMTP_SECURITY_SSL)

# keys every enabled profile must set (EMAIL__<PROFILE>__<KEY>); the rest are optional
REQUIRED_KEYS = (
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USERNAME",
    "SMTP_PASSWORD",
    "FROM_ADDRESS",
    "ALLOWED_RECIPIENTS",
)

# default per-profile hourly cap on sent mails (EMAIL__<PROFILE>__MAX_MAILS_PER_HOUR)
DEFAULT_MAX_MAILS_PER_HOUR = 20

# exact address: local@domain without whitespace or separators
_EXACT_ADDRESS = re.compile(r"^[^@\s,;]+@[^@\s,;]+$")
# domain pattern after the leading @: a plain domain, no wildcards or whitespace
_DOMAIN_PATTERN = re.compile(r"^[^@\s,;*]+$")


class EmailProfileError(ValueError):
    """Invalid profile configuration; the message never contains credential values."""


@dataclass(frozen=True)
class EmailProfile:
    """One fully validated mail profile; all steering values are server-side.

    Attributes:
        name (str): Profile name (from ``EMAIL__<name>__...``).
        smtp_host (str): SMTP server host.
        smtp_port (int): SMTP server port.
        smtp_username (str): Mailbox username.
        smtp_password (str): Mailbox password (workspace secret; never logged).
        smtp_security (str): ``starttls`` (default) or ``ssl``; plaintext is refused.
        from_address (str): Fixed envelope/header sender (must match the mailbox).
        from_name (str): Display name of the sender.
        reply_to (str): Optional server-side reply-to address (empty = none).
        subject_prefix (str): Prefix wrapped in ``[...]`` by the code (default: profile name).
        allowed_recipients (tuple[str, ...]): Normalized allowlist patterns (exact addresses and
            ``@domain`` patterns), lowercased.
        max_mails_per_hour (int): Server-side per-profile hourly cap.
    """

    name: str
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    smtp_security: str
    from_address: str
    from_name: str
    reply_to: str
    subject_prefix: str
    allowed_recipients: tuple[str, ...]
    max_mails_per_hour: int


def parse_allowed_recipients(raw: str) -> tuple[str, ...]:
    """Parses the allowed-recipients allowlist into normalized patterns.

    Entries are separated by comma, semicolon or whitespace (the repository-wide
    list convention of ``env.lists``):
    an exact address (``name@example.com``) matches only that address; a domain
    pattern (``@example.com``, equivalently ``*@example.com``) matches any local
    part at that domain.

    Args:
        raw (str): The raw ``EMAIL__<PROFILE>__ALLOWED_RECIPIENTS`` value.

    Returns:
        tuple[str, ...]: The normalized, lowercased patterns (exact addresses and ``@domain``).

    Raises:
        EmailProfileError: When any entry is malformed.
    """
    patterns: list[str] = []
    for entry in parse_env_list(raw):
        item = entry.strip()
        if not item:
            continue
        if item.startswith("*@"):
            item = item[1:]
        if item.startswith("@"):
            domain = item[1:].strip().lower()
            if not _DOMAIN_PATTERN.match(domain) or "." not in domain:
                raise EmailProfileError(
                    f"malformed domain pattern in allowed recipients: {entry!r}"
                )
            patterns.append(f"@{domain}")
        elif _EXACT_ADDRESS.match(item) and parseaddr(item)[1] == item:
            patterns.append(item.lower())
        else:
            raise EmailProfileError(f"malformed allowed recipient entry: {entry!r}")
    if not patterns:
        raise EmailProfileError("allowed recipients list is empty")
    return tuple(patterns)


def recipient_allowed(allowed: tuple[str, ...], address: str) -> bool:
    """Whether one recipient address matches the profile's allowed recipients.

    Args:
        allowed (tuple[str, ...]): Normalized patterns from :func:`parse_allowed_recipients`.
        address (str): The recipient address to check (display names tolerated via parseaddr).

    Returns:
        bool: True when the address is an exact match or falls under a domain pattern.
    """
    addr = parseaddr(address)[1].strip().lower()
    if not addr:
        return False
    for pattern in allowed:
        if pattern.startswith("@"):
            if addr.endswith(pattern):
                return True
        elif addr == pattern:
            return True
    return False


def _valid_address(value: str) -> bool:
    """Whether a value is exactly one bare email address.

    Args:
        value (str): The raw value to check.

    Returns:
        bool: True when parseaddr yields the value itself as the address.
    """
    return bool(_EXACT_ADDRESS.match(value)) and parseaddr(value)[1] == value


def build_profile(name: str, values: Mapping[str, str]) -> EmailProfile:
    """Validates one collected profile into an :class:`EmailProfile` (fail-closed).

    Args:
        name (str): Profile name.
        values (Mapping[str, str]): The profile's ``<KEY> -> value`` mapping (env values, never logged).

    Returns:
        EmailProfile: The validated profile.

    Raises:
        EmailProfileError: When a required key is missing/blank or a value is
            malformed; the message names keys and profiles, never values.
    """
    missing = [key for key in REQUIRED_KEYS if not values.get(key, "").strip()]
    if missing:
        names = ", ".join(f"{EMAIL_ENV_PREFIX}__{name}__{key}" for key in missing)
        raise EmailProfileError(f"profile {name!r} is incomplete, missing: {names}")

    security = (values.get("SMTP_SECURITY") or SMTP_SECURITY_STARTTLS).strip().lower()
    if security not in ALLOWED_SMTP_SECURITY:
        raise EmailProfileError(
            f"profile {name!r}: SMTP_SECURITY must be one of {ALLOWED_SMTP_SECURITY} "
            f"(plaintext 'none' is refused), got {security!r}"
        )

    port_raw = values["SMTP_PORT"].strip()
    if not port_raw.isdigit() or not 1 <= int(port_raw) <= 65535:
        raise EmailProfileError(
            f"profile {name!r}: SMTP_PORT is not a valid port: {port_raw!r}"
        )

    from_address = values["FROM_ADDRESS"].strip()
    if not _valid_address(from_address):
        raise EmailProfileError(
            f"profile {name!r}: FROM_ADDRESS is not a bare address: {from_address!r}"
        )

    reply_to = values.get("REPLY_TO", "").strip()
    if reply_to and not _valid_address(reply_to):
        raise EmailProfileError(
            f"profile {name!r}: REPLY_TO is not a bare address: {reply_to!r}"
        )

    allowed = parse_allowed_recipients(values["ALLOWED_RECIPIENTS"])

    cap_raw = (values.get("MAX_MAILS_PER_HOUR") or "").strip() or str(
        DEFAULT_MAX_MAILS_PER_HOUR
    )
    if not cap_raw.isdigit() or int(cap_raw) < 1:
        raise EmailProfileError(
            f"profile {name!r}: MAX_MAILS_PER_HOUR is not a positive integer: {cap_raw!r}"
        )

    return EmailProfile(
        name=name,
        smtp_host=values["SMTP_HOST"].strip(),
        smtp_port=int(port_raw),
        smtp_username=values["SMTP_USERNAME"].strip(),
        smtp_password=values["SMTP_PASSWORD"],
        smtp_security=security,
        from_address=from_address,
        from_name=values.get("FROM_NAME", "").strip(),
        reply_to=reply_to,
        subject_prefix=values.get("SUBJECT_PREFIX", "").strip() or name,
        allowed_recipients=allowed,
        max_mails_per_hour=int(cap_raw),
    )


def validate_email_profiles(
    collected: Mapping[str, Mapping[str, str]],
) -> tuple[dict[str, EmailProfile], dict[str, str]]:
    """Validates every collected profile; malformed ones are disabled, not fatal.

    Args:
        collected (Mapping[str, Mapping[str, str]]): Profile name -> {key: value}, as from
            ``worker.workflows.util.profiles.collect_profiles``.

    Returns:
        tuple[dict[str, EmailProfile], dict[str, str]]: Tuple (valid profiles by name, disabled
            profiles with their reason).
    """
    valid: dict[str, EmailProfile] = {}
    disabled: dict[str, str] = {}
    for name in sorted(collected):
        try:
            valid[name] = build_profile(name, collected[name])
        except EmailProfileError as exc:
            disabled[name] = str(exc)
    return valid, disabled
