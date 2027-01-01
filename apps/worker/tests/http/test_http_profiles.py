# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the HTTP auth profile registry (worker.workflows.http.profiles)."""

import pytest
from worker.workflows.http.profiles import (
    HttpProfileError,
    build_profile,
    format_origin,
    load_http_profiles,
    parse_allowed_hosts,
    parse_allowed_origins,
    url_origin,
    validate_http_profiles,
)

pytestmark = pytest.mark.unit


def _complete(**overrides: str) -> dict[str, str]:
    values = {
        "SCHEME": "basic",
        "USERNAME": "dummy-user",
        "PASSWORD": "dummy-pass",
        "ALLOWED_HOSTS": "files.example.org, portal.example.org",
    }
    values.update(overrides)
    return values


def test_url_origin_normalizes_scheme_host_and_effective_port() -> None:
    assert url_origin("HTTPS://Files.Example.ORG/path") == (
        "https",
        "files.example.org",
        443,
    )
    assert url_origin("http://files.example.org:8080/path") == (
        "http",
        "files.example.org",
        8080,
    )
    assert format_origin(("https", "files.example.org", 443)) == (
        "https://files.example.org:443"
    )
    with pytest.raises(ValueError):
        url_origin("https://files.example.org:invalid")


def test_parse_allowed_hosts_normalizes_and_validates() -> None:
    hosts = parse_allowed_hosts(" Files.Example.ORG ,portal.example.org, 10.0.0.8 ")
    assert hosts == frozenset({"files.example.org", "portal.example.org", "10.0.0.8"})
    with pytest.raises(HttpProfileError):
        parse_allowed_hosts("   ")
    with pytest.raises(HttpProfileError):
        parse_allowed_hosts("-invalid-.example.org")
    with pytest.raises(HttpProfileError):
        parse_allowed_hosts("evil..example.org")


def test_parse_allowed_origins_normalizes_and_validates() -> None:
    origins = parse_allowed_origins(
        " HTTPS://Files.Example.ORG ,http://portal.example.org:8080,https://secure.example.org:8443 "
    )
    assert origins == frozenset(
        {
            ("https", "files.example.org", 443),
            ("http", "portal.example.org", 8080),
            ("https", "secure.example.org", 8443),
        }
    )
    assert parse_allowed_origins(" ") == frozenset()
    for raw in (
        "files.example.org",
        "ftp://files.example.org",
        "https://files.example.org/path",
        "https://dummy-user:dummy-pass@files.example.org",  # pii-scan: allow
        "https://files.example.org:invalid",
        "https://evil..example.org",
    ):
        with pytest.raises(HttpProfileError) as excinfo:
            parse_allowed_origins(raw)
        assert "dummy-user" not in str(excinfo.value)
        assert "dummy-pass" not in str(excinfo.value)


def test_build_profile_complete_with_legacy_hosts() -> None:
    profile = build_profile("files", _complete())
    assert profile.name == "files"
    assert profile.scheme == "basic"
    assert profile.username == "dummy-user"
    assert profile.password == "dummy-pass"
    assert profile.allowed_origins == frozenset(
        {
            ("https", "files.example.org", 443),
            ("https", "portal.example.org", 443),
        }
    )


def test_build_profile_with_explicit_origins() -> None:
    profile = build_profile(
        "files",
        _complete(
            ALLOWED_HOSTS="",
            ALLOWED_ORIGINS="http://files.example.org:8080,https://portal.example.org",
        ),
    )
    assert profile.allowed_origins == frozenset(
        {
            ("http", "files.example.org", 8080),
            ("https", "portal.example.org", 443),
        }
    )


def test_build_profile_combines_explicit_origins_and_legacy_hosts() -> None:
    profile = build_profile(
        "files", _complete(ALLOWED_ORIGINS="http://files.example.org:8080")
    )
    assert profile.allowed_origins == frozenset(
        {
            ("http", "files.example.org", 8080),
            ("https", "files.example.org", 443),
            ("https", "portal.example.org", 443),
        }
    )


def test_build_profile_missing_keys_fail_closed_without_values() -> None:
    for missing in ("SCHEME", "USERNAME", "PASSWORD", "ALLOWED_HOSTS"):
        values = _complete()
        values[missing] = "  "
        with pytest.raises(HttpProfileError) as excinfo:
            build_profile("files", values)
        message = str(excinfo.value)
        assert "HTTP__FILES__" + missing in message
        assert "dummy-pass" not in message and "dummy-user" not in message


def test_build_profile_requires_an_origin_key() -> None:
    with pytest.raises(HttpProfileError) as excinfo:
        build_profile("files", _complete(ALLOWED_HOSTS=""))
    message = str(excinfo.value)
    assert "HTTP__FILES__ALLOWED_ORIGINS" in message
    assert "HTTP__FILES__ALLOWED_HOSTS" in message
    assert "dummy-pass" not in message and "dummy-user" not in message


def test_build_profile_rejects_unknown_scheme() -> None:
    with pytest.raises(HttpProfileError) as excinfo:
        build_profile("files", _complete(SCHEME="bearer"))
    assert "SCHEME" in str(excinfo.value)
    assert "dummy-pass" not in str(excinfo.value)


def test_validate_http_profiles_disables_malformed_not_fatal() -> None:
    valid, disabled = validate_http_profiles(
        {
            "files": _complete(),
            "broken": _complete(PASSWORD=""),
        }
    )
    assert sorted(valid) == ["files"]
    assert sorted(disabled) == ["broken"]
    assert "HTTP__BROKEN__PASSWORD" in disabled["broken"]
    assert "dummy-pass" not in disabled["broken"]


def test_load_http_profiles_from_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP__FILES__SCHEME", "basic")
    monkeypatch.setenv("HTTP__FILES__USERNAME", "dummy-user")
    monkeypatch.setenv("HTTP__FILES__PASSWORD", "dummy-pass")
    monkeypatch.setenv("HTTP__FILES__ALLOWED_HOSTS", "files.example.org")
    monkeypatch.setenv("HTTP__BROKEN__SCHEME", "basic")
    monkeypatch.setenv("HTTP_TIMEOUT_S", "60")
    valid, disabled = load_http_profiles()
    assert sorted(valid) == ["files"]
    assert valid["files"].allowed_origins == frozenset(
        {("https", "files.example.org", 443)}
    )
    assert sorted(disabled) == ["broken"]
