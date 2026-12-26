# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Send one plain-text status mail over SMTP (email-smtp-send).

Example start input:

    {
      "profile": "status",
      "to": ["ops@example.com"],
      "subject": "Nightly scan done",
      "body": "12 files processed, 0 errors.",
      "apply_changes": true
    }

The workflow is **profile-based**: each execution targets exactly one mail profile
(``profile``, a single name), and everything that steers the mail is server-side and
profile-scoped in ``EMAIL__<PROFILE>__*`` environment variables (workspace secrets on
the deployment host): sender, reply-to, allowed recipients, subject prefix and caps.
The AI can never invent a recipient, sender or prefix - it can only select within
server-defined circles.

Flow per run: resolve the profile (unknown or incompletely configured = clean error,
nothing sent); validate every ``to`` address against the profile's allowed recipients
(any mismatch fails before any SMTP I/O); enforce the per-profile hourly cap;
build the mail (fixed sender, optional server-side reply-to, ``[prefix]`` subject
added by code, plain text only); send with TLS enforced (``starttls`` default / ``ssl``,
plaintext refused, certificate verification always on); audit-log every attempt.

``apply_changes=false`` (dry run) validates and builds the mail, sends nothing and
reports what would have been sent. All SMTP I/O happens in the single
``send-smtp-mail`` activity; the entrypoint only does pure input checks. The step is
registered only when at least one profile is fully configured (fail-closed
registration in the worker entrypoint).

The result follows the uniform run-report schema: ``target`` (profile), ``kind``
"mail", ``applied`` and ``actions`` (exactly one entry with ``path`` (profile),
``action`` "sent" / "planned" / "error", ``sent``, ``recipients``, ``subject``
(with prefix), ``message_id`` on success, ``error`` on failure); activities never
raise.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import pydantic
from mistralai import workflows

from worker.workflows.email.smtp import (
    SmtpSendError,
    audit_attempt,
    build_mail_message,
    rate_limit_exceeded,
    record_send,
    send_mail,
)
from worker.workflows.util.profiles import collect_profiles

# The env package does filesystem work at import time (root .env discovery), which the
# workflow sandbox forbids; it is first-party and side-effect-safe for workflow code,
# so its email registry is imported as a passthrough module.
with workflows.workflow.unsafe.imports_passed_through():
    from env.email import (
        EMAIL_ENV_PREFIX,
        EmailProfile,
        recipient_allowed,
        validate_email_profiles,
    )

logger = logging.getLogger("worker.email_smtp_send")

EMAIL_WORKFLOW_NAME = "email-smtp-send"

# max subject length in characters (after the server-side prefix): long enough for any
# reasonable status subject, short enough that a mail bomb is structurally impossible
MAX_SUBJECT_CHARS = 500
# max body length in characters: any reasonable status mail passes; overflow is rejected
# with a structured error, never truncated silently
MAX_BODY_CHARS = 100_000


class EmailSmtpSendInput(pydantic.BaseModel):
    """Start input of the email-smtp-send workflow; injected fields are rejected.

    Attributes:
        model_config: Pydantic config; extra (injected) fields are forbidden.
        profile (str): Single mail profile name (server-side configured via
            ``EMAIL__<PROFILE>__*``).
        to (str | list[str]): One address or a list of addresses; every address must
            match the profile's allowed recipients, otherwise the run fails before
            any SMTP I/O.
        subject (str): Mapped to ``Subject: [{prefix}] {subject}`` (brackets added by
            code).
        body (str): Plain text (no HTML, no attachments in v1).
        apply_changes (bool): False = dry run (validate and build, send nothing).
    """

    model_config = pydantic.ConfigDict(extra="forbid")

    profile: str
    to: str | list[str]
    subject: str
    body: str
    apply_changes: bool = True


def load_email_profiles(
    environ: Mapping[str, str] | None = None,
) -> tuple[dict[str, EmailProfile], dict[str, str]]:
    """Collects and validates all ``EMAIL__<PROFILE>__*`` profiles (fail-closed).

    Args:
        environ (Mapping[str, str] | None): The environment mapping to scan; defaults
            to ``os.environ``.

    Returns:
        tuple[dict[str, EmailProfile], dict[str, str]]: Tuple (valid profiles by
        name, disabled profiles with their reason).
    """
    source = os.environ if environ is None else environ
    return validate_email_profiles(collect_profiles(EMAIL_ENV_PREFIX, source))


@workflows.activity(
    name="send-smtp-mail",
    start_to_close_timeout=timedelta(minutes=5),
    retry_policy_max_attempts=2,
)
async def send_smtp_mail(
    profile: str,
    recipients: list[str],
    subject: str,
    body: str,
    apply_changes: bool,
    run_ref: str,
) -> dict[str, Any]:
    """Validates, builds and sends one mail; all SMTP I/O lives in this activity.

    Args:
        profile (str): The mail profile name from the start input.
        recipients (list[str]): The normalized recipient addresses.
        subject (str): The subject from the start input (prefix added when building).
        body (str): The plain-text body.
        apply_changes (bool): False = dry run (validate and build, send nothing).
        run_ref (str): Run reference from the entrypoint, carried into the audit log.

    Returns:
        dict[str, Any]: Dict with sent, profile, recipients, subject (with prefix),
        message_id on success or error; never raises.
    """
    profiles, disabled = load_email_profiles()
    base: dict[str, Any] = {"sent": False, "profile": profile, "recipients": recipients}
    if profile not in profiles:
        error = disabled.get(
            profile,
            f"unknown mail profile {profile!r}; configured profiles: {sorted(profiles)}",
        )
        audit_attempt("rejected", profile, recipients, run_ref, error)
        return {**base, "error": error}
    resolved = profiles[profile]

    rejected = [
        address
        for address in recipients
        if not recipient_allowed(resolved.allowed_recipients, address)
    ]
    if rejected:
        error = (
            f"recipient(s) not in the allowed list of profile {profile!r}: {rejected}"
        )
        audit_attempt("rejected", profile, recipients, run_ref, error)
        return {**base, "error": error}

    if rate_limit_exceeded(resolved):
        error = (
            f"per-profile cap reached: {resolved.max_mails_per_hour} mails per hour "
            f"for profile {profile!r}"
        )
        audit_attempt("rejected", profile, recipients, run_ref, error)
        return {**base, "error": error}

    message = build_mail_message(resolved, recipients, subject, body)
    full_subject = message["Subject"]
    if not apply_changes:
        audit_attempt("planned", profile, recipients, run_ref)
        return {**base, "subject": full_subject}

    try:
        message_id = send_mail(resolved, message, recipients)
    except SmtpSendError as exc:
        audit_attempt("error", profile, recipients, run_ref, str(exc))
        return {**base, "subject": full_subject, "error": str(exc)}
    record_send(resolved)
    audit_attempt("sent", profile, recipients, run_ref)
    return {
        **base,
        "sent": True,
        "subject": full_subject,
        "message_id": message_id,
    }


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "Email: SMTP Send",
    "description": "Sends one plain-text status mail per run over SMTP to the profile's allowed recipients only.",
}


@workflows.workflow.define(
    name=EMAIL_WORKFLOW_NAME,
    on_behalf_of=True,
    execution_timeout=timedelta(hours=1),
)
class EmailSmtpSendWorkflow:
    """Sends one plain-text status mail over SMTP (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: EmailSmtpSendInput) -> dict[str, Any]:
        """Validates the input purely, then delegates all I/O to the activity.

        Args:
            input (EmailSmtpSendInput): The start input (profile, to, subject, body,
                apply_changes).

        Returns:
            dict[str, Any]: The uniform run report: target (profile), kind "mail",
            applied and actions (one entry with path, action (sent | planned |
            error), sent, recipients, subject (with prefix), message_id?, error?).
        """
        profile = input.profile.strip()
        recipients = [input.to] if isinstance(input.to, str) else list(input.to)
        recipients = [address.strip() for address in recipients]

        def _error(message: str) -> dict[str, Any]:
            """Build the error result for a failed send.

            Args:
                message (str): The error message.

            Returns:
                dict[str, Any]: The error result entry.
            """
            return {
                "target": profile,
                "kind": "mail",
                "applied": False,
                "actions": [
                    {
                        "path": profile,
                        "action": "error",
                        "sent": False,
                        "recipients": recipients,
                        "error": message,
                    }
                ],
                "error": message,
            }

        if not profile:
            return _error("profile is required")
        if not recipients or any(not address for address in recipients):
            return _error("at least one recipient in `to` is required")
        if len(input.subject) > MAX_SUBJECT_CHARS:
            return _error(
                f"subject exceeds {MAX_SUBJECT_CHARS} characters; not sent, never truncated"
            )
        if any(char in input.subject for char in "\r\n"):
            return _error("subject must not contain line breaks")
        if len(input.body) > MAX_BODY_CHARS:
            return _error(
                f"body exceeds {MAX_BODY_CHARS} characters; not sent, never truncated"
            )

        run_ref = str(workflows.workflow.uuid4())
        result = await send_smtp_mail(
            profile, recipients, input.subject, input.body, input.apply_changes, run_ref
        )
        if "error" in result:
            applied = False
            action = "error"
        elif not input.apply_changes:
            applied = False
            action = "planned"
        else:
            applied = True
            action = "sent"
        entry: dict[str, Any] = {"path": profile, "action": action, **result}
        report: dict[str, Any] = {
            "target": profile,
            "kind": "mail",
            "applied": applied,
            "actions": [entry],
        }
        if "error" in result:
            report["error"] = result["error"]
        return report
