# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the email-smtp-send workflow: faked smtplib, env-based profiles, full runs."""

import os
import smtplib
from datetime import timedelta
from typing import Any, ClassVar, Generator, Self

import pydantic
import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from temporalio.testing import WorkflowEnvironment
from worker.workflows.email import smtp
from worker.workflows.email.steps.email_smtp_send import (
    MAX_BODY_CHARS,
    MAX_SUBJECT_CHARS,
    EmailSmtpSendInput,
    EmailSmtpSendWorkflow,
    load_email_profiles,
    send_smtp_mail,
)

pytestmark = pytest.mark.integration

PROFILE_ENV = {
    "EMAIL__STATUS__SMTP_HOST": "smtp.example.com",
    "EMAIL__STATUS__SMTP_PORT": "587",
    "EMAIL__STATUS__SMTP_USERNAME": "status@example.com",
    "EMAIL__STATUS__SMTP_PASSWORD": "dummy-password",
    "EMAIL__STATUS__SMTP_SECURITY": "starttls",
    "EMAIL__STATUS__FROM_ADDRESS": "status@example.com",
    "EMAIL__STATUS__FROM_NAME": "Status Mailer",
    "EMAIL__STATUS__REPLY_TO": "reply@example.com",
    "EMAIL__STATUS__ALLOWED_RECIPIENTS": "ops@example.com; @example.org, boss@example.net",
    "EMAIL__STATUS__SUBJECT_PREFIX": "Status",
    "EMAIL__STATUS__MAX_MAILS_PER_HOUR": "3",
}


class FakeSMTP:
    """Faked smtplib.SMTP/SMTP_SSL recording every call; no network."""

    instances: ClassVar[list["FakeSMTP"]] = []
    fail_on: ClassVar[str | None] = None

    def __init__(self, host: str, port: int, **kwargs: Any) -> None:
        self.host = host
        self.port = port
        self.kwargs = kwargs
        self.starttls_context: Any = None
        self.logged_in: tuple[str, str] | None = None
        self.sent: list[tuple[Any, str, list[str]]] = []
        FakeSMTP.instances.append(self)

    def starttls(self, context: Any = None) -> None:
        if FakeSMTP.fail_on == "starttls":
            raise smtplib.SMTPException("plaintext refused")
        self.starttls_context = context

    def login(self, username: str, password: str) -> None:
        if FakeSMTP.fail_on == "login":
            raise smtplib.SMTPAuthenticationError(535, b"rejected")
        self.logged_in = (username, password)

    def send_message(
        self, message: Any, from_addr: str = "", to_addrs: list[str] | None = None
    ) -> None:
        self.sent.append((message, from_addr, list(to_addrs or [])))

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


@pytest.fixture
def profile_env(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Sets one fully configured dummy EMAIL__STATUS__ profile, clearing other EMAIL__ vars."""
    for var in [v for v in os.environ if v.startswith("EMAIL__")]:
        monkeypatch.delenv(var, raising=False)
    for var, value in PROFILE_ENV.items():
        monkeypatch.setenv(var, value)
    return PROFILE_ENV


@pytest.fixture
def fake_smtplib(monkeypatch: pytest.MonkeyPatch) -> Generator[list[FakeSMTP], None, None]:
    """Routes smtplib.SMTP and smtplib.SMTP_SSL to the fake; returns the instance list."""
    FakeSMTP.instances = []
    FakeSMTP.fail_on = None
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    smtp.reset_rate_limits()
    yield FakeSMTP.instances
    smtp.reset_rate_limits()


async def _run(
    temporal_env: WorkflowEnvironment,
    wf_input: EmailSmtpSendInput,
    run_id: str = "test-email",
) -> Any:
    async with create_test_worker(
        temporal_env, [EmailSmtpSendWorkflow], activities=[send_smtp_mail]
    ):
        raw = await temporal_env.client.execute_workflow(
            EmailSmtpSendWorkflow.run,
            wf_input,
            id=run_id,
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        return raw["result"] if isinstance(raw, dict) and "result" in raw else raw


def test_workflow_is_discovered() -> None:
    classes = workflows.discover_all_workflows_in_package("worker.workflows.email")
    names = [workflows.get_workflow_definition(c).name for c in classes]
    assert "email-smtp-send" in names


def test_input_rejects_extra_fields() -> None:
    with pytest.raises(pydantic.ValidationError):
        EmailSmtpSendInput.model_validate(
            {
                "profile": "status",
                "to": "ops@example.com",
                "subject": "s",
                "body": "b",
                "from_": "x@y.z",
            }
        )


def test_load_email_profiles_empty_without_env() -> None:
    valid, disabled = load_email_profiles({})
    assert valid == {} and disabled == {}


def test_load_email_profiles_disabled_on_malformed_allowlist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in [v for v in os.environ if v.startswith("EMAIL__")]:
        monkeypatch.delenv(var, raising=False)
    for var, value in PROFILE_ENV.items():
        monkeypatch.setenv(var, value)
    monkeypatch.setenv("EMAIL__STATUS__ALLOWED_RECIPIENTS", "not-an-address")
    valid, disabled = load_email_profiles()
    assert valid == {}
    assert "status" in disabled


async def test_sends_mail_end_to_end(
    profile_env: dict[str, str],
    fake_smtplib: list[FakeSMTP],
    temporal_env: WorkflowEnvironment,
) -> None:
    result = await _run(
        temporal_env,
        EmailSmtpSendInput(
            profile="status",
            to=["ops@example.com", "anyone@example.org"],
            subject="Scan done",
            body="12 files.",
            apply_changes=True,
        ),
        run_id="test-email-send",
    )
    assert result["actions"][0]["action"] == "sent"
    assert result["applied"] is True
    assert result["actions"][0]["sent"] is True
    assert result["actions"][0]["profile"] == "status"
    assert result["actions"][0]["recipients"] == [
        "ops@example.com",
        "anyone@example.org",
    ]
    assert result["actions"][0]["subject"] == "[Status] Scan done"
    assert result["actions"][0]["message_id"]

    assert len(fake_smtplib) == 1
    server = fake_smtplib[0]
    assert (server.host, server.port) == ("smtp.example.com", 587)
    assert server.starttls_context is not None  # TLS enforced, verification on
    assert server.logged_in == ("status@example.com", "dummy-password")
    message, from_addr, to_addrs = server.sent[0]
    assert from_addr == "status@example.com"
    assert to_addrs == ["ops@example.com", "anyone@example.org"]
    assert message["From"] == "Status Mailer <status@example.com>"
    assert message["Reply-To"] == "reply@example.com"
    assert message["Subject"] == "[Status] Scan done"


async def test_single_string_recipient(
    profile_env: dict[str, str],
    fake_smtplib: list[FakeSMTP],
    temporal_env: WorkflowEnvironment,
) -> None:
    result = await _run(
        temporal_env,
        EmailSmtpSendInput(
            profile="status", to="boss@example.net", subject="Hi", body="b"
        ),
        run_id="test-email-single",
    )
    assert result["actions"][0]["action"] == "sent"
    assert result["actions"][0]["recipients"] == ["boss@example.net"]


async def test_non_matching_recipient_fails_before_smtp(
    profile_env: dict[str, str],
    fake_smtplib: list[FakeSMTP],
    temporal_env: WorkflowEnvironment,
) -> None:
    result = await _run(
        temporal_env,
        EmailSmtpSendInput(
            profile="status",
            to=["ops@example.com", "attacker@evil.example"],  # pii-scan: allow
            subject="Hi",
            body="b",
        ),
        run_id="test-email-rejected",
    )
    assert result["actions"][0]["action"] == "error"
    assert result["actions"][0]["sent"] is False
    assert "attacker@evil.example" in result["error"]  # pii-scan: allow
    assert fake_smtplib == []  # no SMTP I/O happened


async def test_unknown_profile_clean_error(
    profile_env: dict[str, str],
    fake_smtplib: list[FakeSMTP],
    temporal_env: WorkflowEnvironment,
) -> None:
    result = await _run(
        temporal_env,
        EmailSmtpSendInput(
            profile="nope", to="ops@example.com", subject="Hi", body="b"
        ),
        run_id="test-email-unknown",
    )
    assert result["actions"][0]["action"] == "error"
    assert "nope" in result["error"]
    assert fake_smtplib == []


async def test_dry_run_sends_nothing(
    profile_env: dict[str, str],
    fake_smtplib: list[FakeSMTP],
    temporal_env: WorkflowEnvironment,
) -> None:
    result = await _run(
        temporal_env,
        EmailSmtpSendInput(
            profile="status",
            to="ops@example.com",
            subject="Scan done",
            body="12 files.",
            apply_changes=False,
        ),
        run_id="test-email-dry",
    )
    assert result["actions"][0]["action"] == "planned"
    assert result["applied"] is False
    assert result["actions"][0]["sent"] is False
    assert result["actions"][0]["subject"] == "[Status] Scan done"
    assert "message_id" not in result
    assert fake_smtplib == []


async def test_subject_and_body_caps_rejected(
    profile_env: dict[str, str],
    fake_smtplib: list[FakeSMTP],
    temporal_env: WorkflowEnvironment,
) -> None:
    result = await _run(
        temporal_env,
        EmailSmtpSendInput(
            profile="status",
            to="ops@example.com",
            subject="x" * (MAX_SUBJECT_CHARS + 1),
            body="b",
        ),
        run_id="test-email-subject-cap",
    )
    assert result["actions"][0]["action"] == "error"
    assert str(MAX_SUBJECT_CHARS) in result["error"]

    result = await _run(
        temporal_env,
        EmailSmtpSendInput(
            profile="status",
            to="ops@example.com",
            subject="ok",
            body="x" * (MAX_BODY_CHARS + 1),
        ),
        run_id="test-email-body-cap",
    )
    assert result["actions"][0]["action"] == "error"
    assert str(MAX_BODY_CHARS) in result["error"]
    assert fake_smtplib == []


async def test_subject_line_break_rejected(
    profile_env: dict[str, str],
    fake_smtplib: list[FakeSMTP],
    temporal_env: WorkflowEnvironment,
) -> None:
    result = await _run(
        temporal_env,
        EmailSmtpSendInput(
            profile="status", to="ops@example.com", subject="a\nb", body="b"
        ),
        run_id="test-email-subject-newline",
    )
    assert result["actions"][0]["action"] == "error"
    assert fake_smtplib == []


async def test_per_profile_cap_enforced(
    profile_env: dict[str, str],
    fake_smtplib: list[FakeSMTP],
    temporal_env: WorkflowEnvironment,
) -> None:
    for index in range(3):
        result = await _run(
            temporal_env,
            EmailSmtpSendInput(
                profile="status",
                to="ops@example.com",
                subject=f"Mail {index}",
                body="b",
            ),
            run_id=f"test-email-cap-{index}",
        )
        assert result["actions"][0]["action"] == "sent"
    result = await _run(
        temporal_env,
        EmailSmtpSendInput(
            profile="status", to="ops@example.com", subject="one too many", body="b"
        ),
        run_id="test-email-cap-exceeded",
    )
    assert result["actions"][0]["action"] == "error"
    assert "cap" in result["error"]
    assert len(fake_smtplib) == 3  # the rejected run never touched SMTP


async def test_ssl_security_uses_smtp_ssl(
    profile_env: dict[str, str],
    fake_smtplib: list[FakeSMTP],
    temporal_env: WorkflowEnvironment,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EMAIL__STATUS__SMTP_SECURITY", "ssl")
    monkeypatch.setenv("EMAIL__STATUS__SMTP_PORT", "465")
    result = await _run(
        temporal_env,
        EmailSmtpSendInput(
            profile="status", to="ops@example.com", subject="Hi", body="b"
        ),
        run_id="test-email-ssl",
    )
    assert result["actions"][0]["action"] == "sent"
    server = fake_smtplib[0]
    assert server.port == 465
    assert server.kwargs.get("context") is not None  # SMTP_SSL with verifying context
    assert server.starttls_context is None  # no starttls on implicit TLS


async def test_plaintext_security_refused_at_startup(
    profile_env: dict[str, str],
    fake_smtplib: list[FakeSMTP],
    temporal_env: WorkflowEnvironment,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EMAIL__STATUS__SMTP_SECURITY", "none")
    valid, disabled = load_email_profiles()
    assert valid == {}
    assert "status" in disabled
    result = await _run(
        temporal_env,
        EmailSmtpSendInput(
            profile="status", to="ops@example.com", subject="Hi", body="b"
        ),
        run_id="test-email-none",
    )
    assert result["actions"][0]["action"] == "error"
    assert fake_smtplib == []


async def test_smtp_failure_is_structured_error(
    profile_env: dict[str, str],
    fake_smtplib: list[FakeSMTP],
    temporal_env: WorkflowEnvironment,
) -> None:
    FakeSMTP.fail_on = "login"
    result = await _run(
        temporal_env,
        EmailSmtpSendInput(
            profile="status", to="ops@example.com", subject="Hi", body="b"
        ),
        run_id="test-email-smtp-fail",
    )
    assert result["actions"][0]["action"] == "error"
    assert result["actions"][0]["sent"] is False
    assert "SMTP" in result["error"]
    assert "dummy-password" not in result["error"]


def test_audit_log_never_contains_credentials(
    profile_env: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    with caplog.at_level(logging.INFO, logger="worker.email_audit"):
        smtp.audit_attempt("sent", "status", ["ops@example.com"], "run-3")
        smtp.audit_attempt("rejected", "status", ["x@evil.example"], "run-4", "nope")  # pii-scan: allow
    audits = [record.audit for record in caplog.records if hasattr(record, "audit")]
    assert len(audits) == 2
    assert audits[0]["run_id"] == "run-3"
    assert audits[0]["profile"] == "status"
    assert audits[0]["recipients"] == ["ops@example.com"]
    assert audits[0]["outcome"] == "sent"
    assert audits[1]["outcome"] == "rejected"
    assert "dummy-password" not in caplog.text
