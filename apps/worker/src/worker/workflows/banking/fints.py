"""Shared FinTS machinery of the banking area: profiles, dialog, SCA polling, result mapping.

All FinTS I/O happens here, inside activities of the ``banking-fints-*`` steps. The two
workflows are thin handlers on top of this module.

**Profiles** live in host environment variables (workspace secrets on the deployment),
never in workflow input: ``BANKING__<PROFILE>__URL``, ``__USERNAME``, ``__PIN``,
``__BLZ`` and optionally ``__PRODUCT_ID`` (a FinTS product id is mandatory since
python-fints 4; the default below is a generic registered one). A new bank = a new
profile in the secrets, no code change. The PIN is never logged - not even in
structured log context; ``BankProfile`` hides it from its repr.

**Read-only principle**: only account information retrieval (HISPA/HKSAL/HKKAZ
class), never payment or administration business transactions.

**SCA**: on a challenge (nowadays usually a decoupled app approval) the step polls the
challenge's ``resume_method`` for up to ``SCA_POLL_TIMEOUT_S`` seconds, heartbeating so
the progress shows up as execution events. No approval within the window = clean abort
(``ScaTimeoutError``), no partial states, no retry loops. Repeat challenges mid-dialog
are covered by the same mechanism.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from worker.workflows.util.profiles import collect_profiles

logger = logging.getLogger("worker.banking_fints")

BANKING_ENV_PREFIX = "BANKING"

# profile keys every BANKING__<PROFILE>__ group must define to count as configured
REQUIRED_PROFILE_KEYS = ("URL", "USERNAME", "PIN", "BLZ")
# optional profile key overriding the FinTS product id (mandatory since python-fints 4)
OPTIONAL_PROFILE_KEYS = ("PRODUCT_ID",)

# generic FinTS product id used when a profile does not set BANKING__<PROFILE>__PRODUCT_ID
DEFAULT_FINTS_PRODUCT_ID = "9FA3E8A4E0E89A0C0A8D3B1F2"

# seconds the step polls an SCA challenge (decoupled app approval) before a clean abort
SCA_POLL_TIMEOUT_S = 120
# seconds between two SCA status polls (bounds the request rate against the endpoint)
SCA_POLL_INTERVAL_S = 5
# default transaction window in days when neither date_from nor date_to is given
DEFAULT_WINDOW_DAYS = 90


class BankingError(Exception):
    """Banking failure with a credential-free message (surfaces as action "error")."""


class ProfileNotConfiguredError(BankingError):
    """The requested bank profile is unknown or incompletely configured."""


class ScaTimeoutError(BankingError):
    """An SCA challenge was not approved within the polling window (clean abort)."""


@dataclass(frozen=True)
class BankProfile:
    """One resolved bank profile; the PIN is carried but hidden from the repr.

    Attributes:
        name: The profile name (lowercase), e.g. ``primary``.
        url: The FinTS endpoint URL.
        username: The FinTS user id.
        pin: The FinTS PIN (secret; never logged, never in results).
        blz: The bank code (Bankleitzahl) of the endpoint.
        product_id: The FinTS product id (python-fints >= 4 requires one).
    """

    name: str
    url: str
    username: str
    pin: str = field(repr=False)
    blz: str
    product_id: str = DEFAULT_FINTS_PRODUCT_ID


def load_banking_profiles(
    environ: Mapping[str, str] | None = None,
) -> tuple[dict[str, BankProfile], dict[str, str]]:
    """Collects and validates all ``BANKING__<PROFILE>__*`` profiles (fail-closed).

    Args:
        environ: The environment mapping to scan; defaults to ``os.environ``.

    Returns:
        Tuple (valid profiles by name, disabled profiles with their reason). A group
        missing any of REQUIRED_PROFILE_KEYS is disabled, never partially usable.
    """
    import os

    source = os.environ if environ is None else environ
    collected = collect_profiles(BANKING_ENV_PREFIX, source)
    valid: dict[str, BankProfile] = {}
    disabled: dict[str, str] = {}
    for name, keys in sorted(collected.items()):
        missing = [key for key in REQUIRED_PROFILE_KEYS if key not in keys]
        if missing:
            disabled[name] = (
                f"missing environment variable(s) "
                f"BANKING__{name.upper()}__<{','.join(missing)}>"
            )
            continue
        valid[name] = BankProfile(
            name=name,
            url=keys["URL"],
            username=keys["USERNAME"],
            pin=keys["PIN"],
            blz=keys["BLZ"],
            product_id=keys.get("PRODUCT_ID", DEFAULT_FINTS_PRODUCT_ID),
        )
    return valid, disabled


def resolve_profile(name: str, environ: Mapping[str, str] | None = None) -> BankProfile:
    """Resolves exactly one bank profile by name.

    Args:
        name: The profile name from the start input (lowercased before lookup).
        environ: The environment mapping to scan; defaults to ``os.environ``.

    Returns:
        The resolved profile.

    Raises:
        ProfileNotConfiguredError: Unknown or disabled profile; the message names the
            profile and, for disabled ones, the reason - never any credential value.
    """
    valid, disabled = load_banking_profiles(environ)
    key = name.strip().lower()
    if key in valid:
        return valid[key]
    if key in disabled:
        raise ProfileNotConfiguredError(
            f"bank profile {key!r} is not fully configured: {disabled[key]}"
        )
    raise ProfileNotConfiguredError(
        f"unknown bank profile {key!r}; configured profiles: {sorted(valid)}"
    )


def create_fints_client(profile: BankProfile) -> Any:
    """Builds the python-fints PIN/TAN client for one profile (dialog setup).

    The ``fints`` import happens here, inside activity context, so the workflow
    sandbox never loads it at module import time.

    Args:
        profile: The resolved bank profile (endpoint, credentials, product id).

    Returns:
        A configured ``fints.client.FinTS3PinTanClient`` (not yet logged in).
    """
    from fints.client import FinTS3PinTanClient

    return FinTS3PinTanClient(
        profile.blz,
        profile.username,
        profile.pin,
        profile.url,
        product_id=profile.product_id,
    )


async def wait_for_sca(
    challenge: Any,
    timeout_s: float | None = None,
    poll_interval_s: float | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[Any, int]:
    """Polls an SCA challenge until approved, denied or the window expires.

    Each poll calls the challenge's ``resume_method`` (python-fints decoupled flow):
    while it returns another challenge the approval is still pending. A heartbeat is
    sent on every poll so the wait shows up as execution events of the run.

    Args:
        challenge: The ``NeedRetryResponse`` returned by the FinTS operation.
        timeout_s: Polling window in seconds; defaults to SCA_POLL_TIMEOUT_S.
        poll_interval_s: Pause between polls; defaults to SCA_POLL_INTERVAL_S.
        sleep: Awaitable sleep function (injectable for tests).
        clock: Monotonic clock (injectable for tests).

    Returns:
        Tuple (final response, number of challenges seen including the first).

    Raises:
        ScaTimeoutError: No approval within the window; message is credential-free.
    """
    timeout = SCA_POLL_TIMEOUT_S if timeout_s is None else timeout_s
    interval = SCA_POLL_INTERVAL_S if poll_interval_s is None else poll_interval_s
    start = clock()
    current = challenge
    challenges = 1
    while True:
        _heartbeat({"sca_poll": challenges})
        try:
            result = current.resume_method()
        except Exception as exc:
            raise BankingError(
                f"SCA status poll failed: {exc.__class__.__name__}: {exc}"
            ) from exc
        if not _is_challenge(result):
            return result, challenges
        challenges += 1
        if clock() - start >= timeout:
            raise ScaTimeoutError(
                f"SCA approval not given within {int(timeout)} seconds "
                f"({challenges} challenge(s) seen); aborted cleanly, nothing retrieved"
            )
        await sleep(interval)


async def run_with_sca(
    operation: Callable[[], Any],
    timeout_s: float | None = None,
    poll_interval_s: float | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[Any, int]:
    """Runs one FinTS operation, polling SCA challenges until approval or timeout.

    Args:
        operation: Zero-argument callable performing the FinTS request (its return
            value may be a pending challenge).
        timeout_s: SCA polling window in seconds; defaults to SCA_POLL_TIMEOUT_S.
        poll_interval_s: Pause between polls; defaults to SCA_POLL_INTERVAL_S.
        sleep: Awaitable sleep function (injectable for tests).
        clock: Monotonic clock (injectable for tests).

    Returns:
        Tuple (final response, number of SCA challenges seen).

    Raises:
        ScaTimeoutError: No approval within the window (clean abort, nothing partial).
        BankingError: When the operation or a status poll fails.
    """
    try:
        result = operation()
    except Exception as exc:
        raise BankingError(
            f"FinTS request failed: {exc.__class__.__name__}: {exc}"
        ) from exc
    if not _is_challenge(result):
        return result, 0
    final, challenges = await wait_for_sca(
        result,
        timeout_s=timeout_s,
        poll_interval_s=poll_interval_s,
        sleep=sleep,
        clock=clock,
    )
    return final, challenges


def _is_challenge(response: Any) -> bool:
    """Whether a FinTS response is another pending challenge (needs retry/approval).

    Args:
        response: The object returned by an operation or a challenge resume.

    Returns:
        True when the response is a ``NeedRetryResponse`` (approval still pending).
    """
    try:
        from fints.client import NeedRetryResponse
    except ImportError:
        return False
    return isinstance(response, NeedRetryResponse)


def _heartbeat(details: dict[str, Any]) -> None:
    """Sends one activity heartbeat so SCA polling appears as execution events.

    Outside an activity context (unit tests) the SDK heartbeat is a no-op.

    Args:
        details: The heartbeat payload (challenge counters only, never credentials).
    """
    from mistralai.workflows import activity_heartbeat

    try:
        activity_heartbeat(details)
    except RuntimeError:
        pass  # outside an activity context (unit tests) there is nothing to heartbeat


def parse_date(value: str) -> date:
    """Parses one ``YYYY-MM-DD`` date from the start input.

    Args:
        value: The raw input string (already stripped).

    Returns:
        The parsed date.

    Raises:
        BankingError: When the value is not a valid ``YYYY-MM-DD`` date.
    """
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise BankingError(
            f"invalid date {value!r}; expected format YYYY-MM-DD"
        ) from exc


def resolve_window(
    date_from: str, date_to: str, today: date | None = None
) -> tuple[date | None, date | None]:
    """Resolves the transaction time window from the optional input dates.

    Both empty = default ``DEFAULT_WINDOW_DAYS`` days until today; only ``from`` =
    from that date until today; only ``to`` = from the start of availability (None)
    until that date (maps to an HKKAZ request with only the end date set); both =
    the exact window.

    Args:
        date_from: Start date string (empty = unset).
        date_to: End date string (empty = unset).
        today: Reference "today" (injectable for tests); defaults to the real today.

    Returns:
        Tuple (start, end); start may be None (start of availability).

    Raises:
        BankingError: On invalid dates or when start is after end.
    """
    reference = today or date.today()
    start: date | None = parse_date(date_from) if date_from else None
    end: date | None = parse_date(date_to) if date_to else None
    if start is None and end is None:
        start = reference - timedelta(days=DEFAULT_WINDOW_DAYS)
        end = reference
    elif start is None:
        pass  # only `to`: start of availability, None is forwarded to HKKAZ
    elif end is None:
        end = reference
    if start is not None and end is not None and start > end:
        raise BankingError(
            f"date_from {start.isoformat()} is after date_to {end.isoformat()}"
        )
    return start, end


def account_to_dict(account: Any, balance: Any, profile_name: str) -> dict[str, Any]:
    """Maps one FinTS account plus its balance to the run-result schema.

    Fields the endpoint does not report (bic, holder, authorized persons) stay in the
    schema with ``None`` - a profile can hold granted access to accounts of multiple
    holders, and not every endpoint reports them.

    Args:
        account: The FinTS account object (``SEPAAccount`` or compatible fake).
        balance: The balance object returned by ``get_balance`` (or None).
        profile_name: The bank profile the account came from.

    Returns:
        The account dict of the run result.
    """
    return {
        "iban": getattr(account, "iban", None),
        "bic": getattr(account, "bic", None) or None,
        "account_type": getattr(account, "account_type", None),
        "product_name": getattr(account, "product_name", None),
        "currency": getattr(getattr(balance, "amount", balance), "currency", None)
        or getattr(account, "currency", None),
        "balance": _amount_value(balance),
        "holder": getattr(account, "holder_name", None),
        "owners": getattr(account, "owners", None),
        "authorized": getattr(account, "authorized", None),
        "bank_profile": profile_name,
    }


def _amount_value(balance: Any) -> str | None:
    """Extracts the balance value as a decimal string from a FinTS amount object.

    Args:
        balance: The balance/Amount object (or None).

    Returns:
        The decimal string of the balance, or None when unavailable.
    """
    amount = getattr(balance, "amount", balance)
    value = getattr(amount, "value", None)
    return None if value is None else str(value)


def transaction_to_dict(transaction: Any) -> dict[str, Any]:
    """Maps one FinTS transaction to the run-result schema.

    Args:
        transaction: The FinTS transaction object (wraps an mt940/camt data dict).

    Returns:
        The transaction dict with booking date, valuta, counterparty, remittance
        information, amount, currency and customer reference (for duplicate
        detection on overlapping windows).
    """
    data = getattr(transaction, "data", transaction)
    if not isinstance(data, Mapping):
        data = {}
    counterparty: dict[str, Any] = {}
    for key in ("name", "iban", "bic"):
        value = data.get(key)
        if value:
            counterparty[key] = value
    return {
        "booking_date": _iso(data.get("date")),
        "valuta": _iso(data.get("valuta")) or _iso(data.get("date")),
        "counterparty": counterparty or None,
        "remittance_information": data.get("remittance") or data.get("purpose"),
        "amount": str(data["amount"]) if data.get("amount") is not None else None,
        "currency": data.get("currency"),
        "customer_reference": data.get("customer_reference"),
    }


def _iso(value: Any) -> str | None:
    """Renders a date/datetime value as ISO string, passing through None.

    Args:
        value: A date, datetime or None.

    Returns:
        The ISO string, or None.
    """
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)
