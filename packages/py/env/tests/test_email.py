# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the email profile parsing and validation."""

import pytest

from env.email import (
    DEFAULT_MAX_MAILS_PER_HOUR,
    EmailProfileError,
    build_profile,
    parse_allowed_recipients,
    recipient_allowed,
    validate_email_profiles,
)


def _valid_profile_values() -> dict[str, str]:
    return {
        "SMTP_HOST": "smtp.example.com",
        "SMTP_PORT": "587",
        "SMTP_USERNAME": "user@example.com",
        "SMTP_PASSWORD": "secret",
        "FROM_ADDRESS": "user@example.com",
        "ALLOWED_RECIPIENTS": "admin@example.com,@trusted.org",
    }


def test_parse_allowed_recipients_exact_addresses() -> None:
    result = parse_allowed_recipients("a@example.com, b@test.org")  # pii-scan: allow
    assert result == ("a@example.com", "b@test.org")  # pii-scan: allow


def test_parse_allowed_recipients_domain_patterns() -> None:
    result = parse_allowed_recipients("@example.com, *@trusted.org")  # pii-scan: allow
    assert result == ("@example.com", "@trusted.org")  # pii-scan: allow


def test_parse_allowed_recipients_mixed() -> None:
    result = parse_allowed_recipients("user@example.com @trusted.org; other@test.net")  # pii-scan: allow
    assert result == ("user@example.com", "@trusted.org", "other@test.net")  # pii-scan: allow


def test_parse_allowed_recipients_empty_raises() -> None:
    with pytest.raises(EmailProfileError, match="allowed recipients list is empty"):
        parse_allowed_recipients("")


def test_parse_allowed_recipients_malformed_raises() -> None:
    with pytest.raises(EmailProfileError, match="malformed allowed recipient entry"):
        parse_allowed_recipients("not-an-email")


def test_parse_allowed_recipients_malformed_domain_raises() -> None:
    with pytest.raises(EmailProfileError, match="malformed domain pattern"):
        parse_allowed_recipients("@no_dot")


def test_recipient_allowed_exact_match() -> None:
    allowed = ("user@example.com",)
    assert recipient_allowed(allowed, "user@example.com") is True
    assert recipient_allowed(allowed, "User@Example.com") is True


def test_recipient_allowed_domain_pattern() -> None:
    allowed = ("@example.com",)
    assert recipient_allowed(allowed, "anyone@example.com") is True
    assert recipient_allowed(allowed, "other@trusted.org") is False  # pii-scan: allow


def test_recipient_allowed_display_name() -> None:
    allowed = ("user@example.com",)
    assert recipient_allowed(allowed, "User <user@example.com>") is True


def test_recipient_allowed_empty_address() -> None:
    allowed = ("user@example.com",)
    assert recipient_allowed(allowed, "") is False


def test_build_profile_valid() -> None:
    profile = build_profile("test", _valid_profile_values())
    assert profile.name == "test"
    assert profile.smtp_host == "smtp.example.com"
    assert profile.smtp_port == 587
    assert profile.smtp_security == "starttls"
    assert profile.from_address == "user@example.com"
    assert profile.max_mails_per_hour == DEFAULT_MAX_MAILS_PER_HOUR
    assert profile.allowed_recipients == ("admin@example.com", "@trusted.org")


def test_build_profile_missing_required_key() -> None:
    values = _valid_profile_values()
    del values["SMTP_HOST"]
    with pytest.raises(EmailProfileError, match="is incomplete, missing"):
        build_profile("test", values)


def test_build_profile_invalid_security() -> None:
    values = _valid_profile_values()
    values["SMTP_SECURITY"] = "plaintext"
    with pytest.raises(EmailProfileError, match="SMTP_SECURITY must be one of"):
        build_profile("test", values)


def test_build_profile_invalid_port() -> None:
    values = _valid_profile_values()
    values["SMTP_PORT"] = "99999"
    with pytest.raises(EmailProfileError, match="SMTP_PORT is not a valid port"):
        build_profile("test", values)


def test_build_profile_invalid_from_address() -> None:
    values = _valid_profile_values()
    values["FROM_ADDRESS"] = "not-an-email"
    with pytest.raises(EmailProfileError, match="FROM_ADDRESS is not a bare address"):
        build_profile("test", values)


def test_build_profile_invalid_reply_to() -> None:
    values = _valid_profile_values()
    values["REPLY_TO"] = "not-an-email"
    with pytest.raises(EmailProfileError, match="REPLY_TO is not a bare address"):
        build_profile("test", values)


def test_build_profile_invalid_max_mails() -> None:
    values = _valid_profile_values()
    values["MAX_MAILS_PER_HOUR"] = "0"
    with pytest.raises(EmailProfileError, match="MAX_MAILS_PER_HOUR is not a positive integer"):
        build_profile("test", values)


def test_build_profile_custom_max_mails() -> None:
    values = _valid_profile_values()
    values["MAX_MAILS_PER_HOUR"] = "50"
    profile = build_profile("test", values)
    assert profile.max_mails_per_hour == 50


def test_build_profile_ssl_security() -> None:
    values = _valid_profile_values()
    values["SMTP_SECURITY"] = "ssl"
    profile = build_profile("test", values)
    assert profile.smtp_security == "ssl"


def test_validate_email_profiles_mixed() -> None:
    collected = {
        "valid": _valid_profile_values(),
        "invalid": {**_valid_profile_values(), "SMTP_PORT": "bad"},
    }
    valid, disabled = validate_email_profiles(collected)
    assert "valid" in valid
    assert "invalid" in disabled
    assert "SMTP_PORT" in disabled["invalid"]


def test_validate_email_profiles_all_valid() -> None:
    collected = {"p1": _valid_profile_values(), "p2": _valid_profile_values()}
    valid, disabled = validate_email_profiles(collected)
    assert len(valid) == 2
    assert len(disabled) == 0
