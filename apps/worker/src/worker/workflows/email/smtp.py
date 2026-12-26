# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""SMTP machinery of the email area: message building, TLS-enforced send, audit, rate limit.

All SMTP I/O happens here, inside activities of the ``email-smtp-send`` step. TLS is
always enforced (``starttls`` default, ``ssl``; plaintext refused) and certificate
verification is always on (``ssl.create_default_context()``). The audit log records
every attempt - allowed and rejected - with timestamp, run reference, profile,
recipients and outcome, never credentials.

The per-profile hourly cap is in-memory per worker process; the deployment runs a
single worker, so the cap holds deployment-wide (caveat documented in OPERATIONS.md).
"""

from __future__ import annotations

import logging
import smtplib
import ssl
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from mistralai import workflows

# The env package does filesystem work at import time (root .env discovery), which the
# workflow sandbox forbids; it is first-party and side-effect-safe for workflow code,
# so its email registry is imported as a passthrough module.
with workflows.workflow.unsafe.imports_passed_through():
    from env.email import SMTP_SECURITY_SSL, EmailProfile

logger = logging.getLogger("worker.email_smtp")
audit_logger = logging.getLogger("worker.email_audit")

# SMTP connect/command timeout in seconds (bounds a hung or blackholed server)
SMTP_TIMEOUT_S = 30
# window of the per-profile hourly send cap, in seconds
RATE_LIMIT_WINDOW_S = 3600

# in-memory per-profile send timestamps (monotonic clock), per worker process
_send_times: dict[str, list[float]] = {}


class SmtpSendError(Exception):
    """SMTP failure with a credential-free message (surfaces as action "error")."""


def prefixed_subject(profile: EmailProfile, subject: str) -> str:
    """Builds the final subject: the server-side prefix wrapped in square brackets.

    Args:
        profile (EmailProfile): The resolved mail profile (its subject prefix).
        subject (str): The subject from the start input.

    Returns:
        str: ``"[<prefix>] <subject>"``; the brackets are added by code, never by
        input.
    """
    return f"[{profile.subject_prefix}] {subject}"


def build_mail_message(
    profile: EmailProfile, recipients: Sequence[str], subject: str, body: str
) -> EmailMessage:
    """Builds the plain-text mail from server-side profile values only.

    Args:
        profile (EmailProfile): The resolved mail profile (sender, reply-to, prefix).
        recipients (Sequence[str]): Validated recipient addresses.
        subject (str): The subject from the start input (prefix added here).
        body (str): The plain-text body (no HTML, no attachments in v1).

    Returns:
        EmailMessage: The message with From (address + display name), optional
        Reply-To, To, bracketed Subject, Message-ID and plain-text content.
    """
    message = EmailMessage()
    message["From"] = formataddr((profile.from_name, profile.from_address))
    if profile.reply_to:
        message["Reply-To"] = profile.reply_to
    message["To"] = ", ".join(recipients)
    message["Subject"] = prefixed_subject(profile, subject)
    message["Message-ID"] = make_msgid(domain=profile.from_address.split("@", 1)[-1])
    message.set_content(body)
    return message


def send_mail(
    profile: EmailProfile, message: EmailMessage, recipients: Sequence[str]
) -> str:
    """Sends one mail over SMTP with TLS enforced and verification always on.

    Args:
        profile (EmailProfile): The resolved mail profile (host, port, credentials,
            security).
        message (EmailMessage): The built message (envelope sender taken from the
            profile).
        recipients (Sequence[str]): The envelope recipients (already validated
            against the allowlist).

    Returns:
        str: The Message-ID of the sent mail.

    Raises:
        SmtpSendError: On any SMTP/TLS failure; the message is credential-free.
    """
    context = ssl.create_default_context()
    try:
        server: smtplib.SMTP
        if profile.smtp_security == SMTP_SECURITY_SSL:
            server = smtplib.SMTP_SSL(
                profile.smtp_host,
                profile.smtp_port,
                timeout=SMTP_TIMEOUT_S,
                context=context,
            )
        else:
            server = smtplib.SMTP(
                profile.smtp_host, profile.smtp_port, timeout=SMTP_TIMEOUT_S
            )
        with server:
            if profile.smtp_security != SMTP_SECURITY_SSL:
                server.starttls(context=context)
            server.login(profile.smtp_username, profile.smtp_password)
            server.send_message(
                message, from_addr=profile.from_address, to_addrs=list(recipients)
            )
        return str(message["Message-ID"])
    except Exception as exc:
        raise SmtpSendError(
            f"SMTP send via {profile.smtp_host}:{profile.smtp_port} failed: "
            f"{exc.__class__.__name__}: {exc}"
        ) from exc


def rate_limit_exceeded(profile: EmailProfile, now: float | None = None) -> bool:
    """Whether the per-profile hourly cap is already reached (prunes old entries).

    Args:
        profile (EmailProfile): The resolved mail profile (carries the cap).
        now (float | None): Monotonic timestamp (injectable for tests); defaults to
            time.monotonic().

    Returns:
        bool: True when ``max_mails_per_hour`` sends already happened inside the
        window.
    """
    moment = time.monotonic() if now is None else now
    times = [
        t for t in _send_times.get(profile.name, []) if moment - t < RATE_LIMIT_WINDOW_S
    ]
    _send_times[profile.name] = times
    return len(times) >= profile.max_mails_per_hour


def record_send(profile: EmailProfile, now: float | None = None) -> None:
    """Records one sent mail against the per-profile hourly cap.

    Args:
        profile (EmailProfile): The resolved mail profile.
        now (float | None): Monotonic timestamp (injectable for tests); defaults to
            time.monotonic().
    """
    moment = time.monotonic() if now is None else now
    _send_times.setdefault(profile.name, []).append(moment)


def reset_rate_limits() -> None:
    """Clears all in-memory rate-limit state (used by tests)."""
    _send_times.clear()


def audit_attempt(
    outcome: str,
    profile: str,
    recipients: Sequence[str],
    run_ref: str,
    error: str = "",
) -> None:
    """Writes one audit log line for a mail attempt - never credentials.

    Args:
        outcome (str): ``sent`` | ``planned`` | ``rejected`` | ``error``.
        profile (str): The mail profile name.
        recipients (Sequence[str]): The requested recipients.
        run_ref (str): The run reference from the workflow entrypoint.
        error (str): Optional credential-free error message.
    """
    audit_logger.info(
        "email attempt",
        extra={
            "audit": {
                "timestamp": datetime.now(UTC).isoformat(),
                "run_id": run_ref,
                "profile": profile,
                "recipients": list(recipients),
                "outcome": outcome,
                "error": error,
            }
        },
    )
