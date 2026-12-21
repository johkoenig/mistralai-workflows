# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the HTTP auth profile registry (worker.workflows.http.profiles)."""

import pytest
from worker.workflows.http.profiles import (
    HttpProfileError,
    build_profile,
    host_allowed,
    load_http_profiles,
    parse_allowed_hosts,
    validate_http_profiles,
)

pytestmark = pytest.mark.unit


def _complete(**overrides):
    values = {
        "SCHEME": "basic",
        "USERNAME": "dummy-user",
        "PASSWORD": "dummy-pass",
        "ALLOWED_HOSTS": "files.example.org, portal.example.org",
    }
    values.update(overrides)
    return values


def test_parse_allowed_hosts_normalizes_and_validates():
    hosts = parse_allowed_hosts(" Files.Example.ORG ,portal.example.org, 10.0.0.8 ")
    assert hosts == frozenset({"files.example.org", "portal.example.org", "10.0.0.8"})
    with pytest.raises(HttpProfileError):
        parse_allowed_hosts("   ")
    with pytest.raises(HttpProfileError):
        parse_allowed_hosts("-invalid-.example.org")
    with pytest.raises(HttpProfileError):
        parse_allowed_hosts("evil..example.org")


def test_host_allowed():
    hosts = parse_allowed_hosts("files.example.org")
    assert host_allowed(hosts, "files.example.org")
    assert host_allowed(hosts, "FILES.example.org")
    assert not host_allowed(hosts, "files.example.org.evil.example")
    assert not host_allowed(hosts, "other.example.org")


def test_build_profile_complete():
    profile = build_profile("files", _complete())
    assert profile.name == "files"
    assert profile.scheme == "basic"
    assert profile.username == "dummy-user"
    assert profile.password == "dummy-pass"
    assert profile.allowed_hosts == frozenset(
        {"files.example.org", "portal.example.org"}
    )


def test_build_profile_missing_keys_fail_closed_without_values():
    for missing in ("SCHEME", "USERNAME", "PASSWORD", "ALLOWED_HOSTS"):
        values = _complete()
        values[missing] = "  "
        with pytest.raises(HttpProfileError) as excinfo:
            build_profile("files", values)
        message = str(excinfo.value)
        assert "HTTP__FILES__" + missing in message
        assert "dummy-pass" not in message and "dummy-user" not in message


def test_build_profile_rejects_unknown_scheme():
    with pytest.raises(HttpProfileError) as excinfo:
        build_profile("files", _complete(SCHEME="bearer"))
    assert "SCHEME" in str(excinfo.value)
    assert "dummy-pass" not in str(excinfo.value)


def test_validate_http_profiles_disables_malformed_not_fatal():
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


def test_load_http_profiles_from_environ(monkeypatch):
    monkeypatch.setenv("HTTP__FILES__SCHEME", "basic")
    monkeypatch.setenv("HTTP__FILES__USERNAME", "dummy-user")
    monkeypatch.setenv("HTTP__FILES__PASSWORD", "dummy-pass")
    monkeypatch.setenv("HTTP__FILES__ALLOWED_HOSTS", "files.example.org")
    monkeypatch.setenv("HTTP__BROKEN__SCHEME", "basic")  # incomplete -> disabled
    monkeypatch.setenv("HTTP_TIMEOUT_S", "60")  # not a profile var, must be ignored
    valid, disabled = load_http_profiles()
    assert sorted(valid) == ["files"]
    assert valid["files"].allowed_hosts == frozenset({"files.example.org"})
    assert sorted(disabled) == ["broken"]
