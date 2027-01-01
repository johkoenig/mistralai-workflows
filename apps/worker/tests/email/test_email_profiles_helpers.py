# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the profile machinery: util profiles helper, env email registry, smtp helpers."""

import pytest
from env.email import (
    DEFAULT_MAX_MAILS_PER_HOUR,
    EmailProfile,
    EmailProfileError,
    build_profile,
    parse_allowed_recipients,
    recipient_allowed,
    validate_email_profiles,
)
from worker.workflows.email import smtp
from worker.workflows.util.profiles import (
    collect_profiles,
    profile_env_name,
    split_profile_env_var,
)

pytestmark = pytest.mark.unit


def test_profile_env_name_roundtrip() -> None:
    var = profile_env_name("EMAIL", "STATUS", "SMTP_HOST")
    assert var == "EMAIL__STATUS__SMTP_HOST"
    assert split_profile_env_var(var) == ("EMAIL", "STATUS", "SMTP_HOST")


def test_split_profile_env_var_multiword_name_and_key() -> None:
    assert split_profile_env_var("EMAIL__MY_MAIL__MAX_MAILS_PER_HOUR") == (
        "EMAIL",
        "MY_MAIL",
        "MAX_MAILS_PER_HOUR",
    )
    assert split_profile_env_var("EMAIL_STATUS") is None
    assert split_profile_env_var("lowercase__x__y") is None
    assert split_profile_env_var("PLAIN_VAR") is None


def test_collect_profiles_filters_prefix_and_blanks() -> None:
    environ = {
        "EMAIL__STATUS__SMTP_HOST": "smtp.example.com",
        "EMAIL__STATUS__SMTP_PORT": "587",
        "EMAIL__STATUS__FROM_NAME": "  ",
        "EMAIL__OTHER__SMTP_HOST": "smtp2.example.com",
        "OTHER__STATUS__SMTP_HOST": "nope",
        "UNRELATED": "x",
    }
    collected = collect_profiles("EMAIL", environ)
    assert collected == {
        "status": {"SMTP_HOST": "smtp.example.com", "SMTP_PORT": "587"},
        "other": {"SMTP_HOST": "smtp2.example.com"},
    }


def test_parse_allowed_recipients_formats() -> None:
    patterns = parse_allowed_recipients(
        "ops@example.com; @example.org, *@example.net\nBoss@Example.COM"
    )
    assert patterns == (
        "ops@example.com",
        "@example.org",
        "@example.net",
        "boss@example.com",
    )


def test_parse_allowed_recipients_malformed() -> None:
    for raw in ("", "   ", "not-an-address", "@", "*@", "a@b@c", "Name <a@b.com>"):  # pii-scan: allow
        with pytest.raises(EmailProfileError):
            parse_allowed_recipients(raw)


def test_recipient_allowed_exact_and_domain() -> None:
    allowed = parse_allowed_recipients("ops@example.com; @example.org")
    assert recipient_allowed(allowed, "ops@example.com")
    assert recipient_allowed(allowed, "OPS@EXAMPLE.COM")
    assert recipient_allowed(allowed, "anyone@example.org")
    assert recipient_allowed(allowed, "Dr. Who <anyone@example.org>")
    assert not recipient_allowed(allowed, "ops@example.com.evil.net")  # pii-scan: allow
    assert not recipient_allowed(allowed, "other@example.com")
    assert not recipient_allowed(allowed, "x@sub.example.org")  # pii-scan: allow
    assert not recipient_allowed(allowed, "not-an-address")


FULL_PROFILE = {
    "SMTP_HOST": "smtp.example.com",
    "SMTP_PORT": "587",
    "SMTP_USERNAME": "status@example.com",
    "SMTP_PASSWORD": "dummy-password",
    "SMTP_SECURITY": "starttls",
    "FROM_ADDRESS": "status@example.com",
    "FROM_NAME": "Status Mailer",
    "REPLY_TO": "reply@example.com",
    "ALLOWED_RECIPIENTS": "ops@example.com; @example.org",
    "SUBJECT_PREFIX": "Status",
    "MAX_MAILS_PER_HOUR": "7",
}


def test_build_profile_full() -> None:
    profile = build_profile("status", FULL_PROFILE)
    assert profile.name == "status"
    assert profile.smtp_host == "smtp.example.com"
    assert profile.smtp_port == 587
    assert profile.smtp_security == "starttls"
    assert profile.from_name == "Status Mailer"
    assert profile.reply_to == "reply@example.com"
    assert profile.subject_prefix == "Status"
    assert profile.max_mails_per_hour == 7
    assert profile.allowed_recipients == ("ops@example.com", "@example.org")


def test_build_profile_defaults() -> None:
    values = {
        key: value
        for key, value in FULL_PROFILE.items()
        if key
        not in (
            "SMTP_SECURITY",
            "FROM_NAME",
            "REPLY_TO",
            "SUBJECT_PREFIX",
            "MAX_MAILS_PER_HOUR",
        )
    }
    profile = build_profile("status", values)
    assert profile.smtp_security == "starttls"
    assert profile.from_name == ""
    assert profile.reply_to == ""
    assert profile.subject_prefix == "status"
    assert profile.max_mails_per_hour == DEFAULT_MAX_MAILS_PER_HOUR


def test_build_profile_fail_closed() -> None:
    incomplete = {k: v for k, v in FULL_PROFILE.items() if k != "SMTP_PASSWORD"}
    with pytest.raises(EmailProfileError) as excinfo:
        build_profile("status", incomplete)
    assert "SMTP_PASSWORD" in str(excinfo.value)
    assert "dummy" not in str(excinfo.value)

    with pytest.raises(EmailProfileError):
        build_profile("status", {**FULL_PROFILE, "SMTP_SECURITY": "none"})
    with pytest.raises(EmailProfileError):
        build_profile("status", {**FULL_PROFILE, "SMTP_PORT": "notaport"})
    with pytest.raises(EmailProfileError):
        build_profile("status", {**FULL_PROFILE, "FROM_ADDRESS": "not an address"})
    with pytest.raises(EmailProfileError):
        build_profile("status", {**FULL_PROFILE, "ALLOWED_RECIPIENTS": "nope"})
    with pytest.raises(EmailProfileError):
        build_profile("status", {**FULL_PROFILE, "MAX_MAILS_PER_HOUR": "0"})


def test_validate_email_profiles_disables_malformed_only() -> None:
    valid, disabled = validate_email_profiles(
        {
            "GOOD": FULL_PROFILE,
            "BAD": {"SMTP_HOST": "smtp.example.com"},
        }
    )
    assert list(valid) == ["GOOD"]
    assert list(disabled) == ["BAD"]
    assert "missing" in disabled["BAD"]


def _profile(**overrides: str) -> EmailProfile:
    values = {**FULL_PROFILE, **overrides}
    return build_profile("status", values)


def test_prefixed_subject_and_message_building() -> None:
    profile = _profile()
    message = smtp.build_mail_message(
        profile, ["ops@example.com", "anyone@example.org"], "Scan done", "12 files."
    )
    assert smtp.prefixed_subject(profile, "Scan done") == "[Status] Scan done"
    assert message["Subject"] == "[Status] Scan done"
    assert message["From"] == "Status Mailer <status@example.com>"
    assert message["Reply-To"] == "reply@example.com"
    assert message["To"] == "ops@example.com, anyone@example.org"
    assert message["Message-ID"]
    assert message.get_content_type() == "text/plain"
    assert message.get_content().strip() == "12 files."


def test_message_without_optional_headers() -> None:
    profile = _profile(FROM_NAME="", REPLY_TO="")
    message = smtp.build_mail_message(profile, ["ops@example.com"], "Hi", "body")
    assert message["From"] == "status@example.com"
    assert "Reply-To" not in message
    assert message["Subject"] == "[Status] Hi"


def test_rate_limit_per_profile() -> None:
    smtp.reset_rate_limits()
    profile = _profile(MAX_MAILS_PER_HOUR="2")
    assert not smtp.rate_limit_exceeded(profile, now=1000.0)
    smtp.record_send(profile, now=1000.0)
    assert not smtp.rate_limit_exceeded(profile, now=1001.0)
    smtp.record_send(profile, now=1002.0)
    assert smtp.rate_limit_exceeded(profile, now=1003.0)
    # window slides: after RATE_LIMIT_WINDOW_S the cap is free again
    assert not smtp.rate_limit_exceeded(
        profile, now=1000.0 + smtp.RATE_LIMIT_WINDOW_S + 1
    )
    # other profiles are independent
    other = build_profile("other", {**FULL_PROFILE, "MAX_MAILS_PER_HOUR": "1"})
    assert not smtp.rate_limit_exceeded(other, now=1003.0)
    smtp.reset_rate_limits()
