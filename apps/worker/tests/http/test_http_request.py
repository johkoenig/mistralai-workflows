# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the http-request workflow (Stateless Request): pure helpers, auth paths, faked runs."""

import base64
import hashlib
import os
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from temporalio.testing import WorkflowEnvironment
from worker.workflows.http import http_request
from worker.workflows.http.http_request import (
    HttpRequestInput,
    HttpRequestWorkflow,
    build_request_headers,
    check_method,
    clamp_limits,
    encode_body,
    ensure_public_target,
    request_inline,
    resolve_profile,
    validate_url,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def dns_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stubs DNS resolution to one public address, so the egress guard runs
    hermetically (no request or lookup leaves the test process)."""
    monkeypatch.setattr(
        http_request, "_resolve_host", lambda host, port: ["93.184.216.34"]
    )


@pytest.fixture
def http_files_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    """One complete dummy auth profile in env vars (values never appear in errors)."""
    monkeypatch.setenv("HTTP__FILES__SCHEME", "basic")
    monkeypatch.setenv("HTTP__FILES__USERNAME", "dummy-user-a")
    monkeypatch.setenv("HTTP__FILES__PASSWORD", "dummy-pass-a")
    monkeypatch.setenv("HTTP__FILES__ALLOWED_HOSTS", "files.example.org")


def test_validate_url() -> None:
    assert validate_url("https://example.org/page") is None
    assert validate_url("http://example.org") is None
    assert validate_url("ftp://example.org/x") is not None
    assert validate_url("example.org/no-scheme") is not None
    assert validate_url("https://") is not None


def test_safe_url_strips_query_and_fragment() -> None:
    from worker.workflows.http.http_request import _safe_url

    assert (
        _safe_url("https://files.example.org/dl?sig=dummy-secret&x=1#frag")
        == "https://files.example.org/dl"
    )
    assert _safe_url("https://example.org") == "https://example.org"


def test_safe_url_strips_userinfo() -> None:
    from worker.workflows.http.http_request import _safe_url

    assert (
        _safe_url("https://dummy-user:dummy-pass@files.example.org/dl?sig=x")  # pii-scan: allow
        == "https://files.example.org/dl"
    )
    assert (
        _safe_url("https://dummy-user:dummy-pass@example.org:8443/x")
        == "https://example.org:8443/x"
    )
    assert (
        _safe_url("https://dummy-user:dummy-pass@[2001:db8::1]/x")
        == "https://[2001:db8::1]/x"
    )


def test_validate_url_rejects_userinfo() -> None:
    error = validate_url("https://dummy-user:dummy-pass@example.org/x")
    assert error is not None
    assert "dummy-pass" not in error
    assert "dummy-user" not in error


def test_validate_url_error_never_contains_query_string() -> None:
    error = validate_url("ftp://example.org/x?sig=dummy-secret")
    assert error is not None
    assert "dummy-secret" not in error


async def test_request_core_error_and_result_never_contain_query_string(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/x":
            return _response(404, str(request.url), b"not found")
        return _response(200, str(request.url), b"ok")

    _mock_transport(monkeypatch, handler)
    with (
        caplog.at_level("INFO", logger="worker.http_request"),
        pytest.raises(http_request.RequestError) as excinfo,
    ):
        await http_request._request_core(
            "https://unmatched.example.org/x?sig=dummy-secret",
            "GET",
            {},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "",
        )
    assert "dummy-secret" not in str(excinfo.value)

    result = await http_request.request_inline(
        "https://unmatched.example.org/y?sig=dummy-secret",
        "GET",
        {},
        "",
        "",
        "",
        30,
        1024,
        1024,
        2,
        "",
    )
    assert "dummy-secret" not in str(result)
    assert result["url"] == "https://unmatched.example.org/y"
    assert result["final_url"] == "https://unmatched.example.org/y"
    for record in caplog.records:
        assert "dummy-secret" not in record.getMessage()


def test_validate_url_rejects_non_public_ip_literals() -> None:
    for url in (
        "http://127.0.0.1/",
        "http://10.0.0.5/x",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://0.0.0.0/",
    ):
        assert validate_url(url) is not None, url
    assert validate_url("http://93.184.216.34/") is None


async def test_ensure_public_target() -> None:
    public = lambda host, port: ["93.184.216.34"]
    private = lambda host, port: ["10.0.0.9"]
    await ensure_public_target("https://ok.example.org/", resolver=public)
    await ensure_public_target("http://93.184.216.34/", resolver=public)
    with pytest.raises(http_request.RequestError):
        await ensure_public_target("http://169.254.169.254/", resolver=public)
    with pytest.raises(http_request.RequestError):
        await ensure_public_target("https://internal.example.org/", resolver=private)
    with pytest.raises(http_request.RequestError):
        await ensure_public_target("ftp://example.org/", resolver=public)


async def test_ensure_public_target_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    public = lambda host, port: ["93.184.216.34"]
    monkeypatch.setattr(
        http_request, "HTTP_REQUEST_ALLOWED_HOSTS", frozenset({"allowed.example.org"})
    )
    await ensure_public_target("https://allowed.example.org/", resolver=public)
    with pytest.raises(http_request.RequestError) as excinfo:
        await ensure_public_target("https://other.example.org/", resolver=public)
    assert "HTTP_REQUEST_ALLOWED_HOSTS" in str(excinfo.value)


async def test_request_core_redirect_to_internal_target_blocked(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/redir":
            return _response(
                302,
                str(request.url),
                headers={"location": "http://169.254.169.254/latest/meta-data/"},
            )
        return _response(200, str(request.url), b"ok")

    seen = _mock_transport(monkeypatch, handler)
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://unmatched.example.org/redir",
            "GET",
            {},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "",
        )
    assert "not a public, globally routable address" in str(excinfo.value)
    assert all("169.254.169.254" not in str(request.url) for request in seen)


async def test_request_core_redirect_followed_within_public(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/a":
            return _response(302, str(request.url), headers={"location": "/b"})
        return _response(200, str(request.url), b"ok")

    _mock_transport(monkeypatch, handler)
    result = await http_request._request_core(
        "https://unmatched.example.org/a", "GET", {}, "", "", "", 30, 1024, 1024, 2, ""
    )
    assert result["body_bytes"] == b"ok"
    assert result["final_url"].endswith("/b")


async def test_request_core_same_origin_redirect_keeps_credentials(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/a":
            return _response(
                302,
                str(request.url),
                headers={"location": "https://unmatched.example.org/b"},
            )
        assert request.headers.get("Cookie") == "session=abc123"
        assert request.headers.get("Authorization") == "Bearer dummy-token"
        return _response(200, str(request.url), b"ok")

    seen = _mock_transport(monkeypatch, handler)
    result = await http_request._request_core(
        "https://unmatched.example.org:443/a",
        "GET",
        {"Cookie": "session=abc123", "Authorization": "Bearer dummy-token"},
        "",
        "",
        "",
        30,
        1024,
        1024,
        2,
        "",
    )
    assert result["body_bytes"] == b"ok"
    assert seen[1].headers.get("Cookie") == "session=abc123"


async def test_request_core_cross_origin_redirect_strips_credentials(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "unmatched.example.org":
            return _response(
                302,
                str(request.url),
                headers={"location": "https://other-public.example.org/x"},
            )
        return _response(200, str(request.url), b"ok")

    seen = _mock_transport(monkeypatch, handler)
    result = await http_request._request_core(
        "https://unmatched.example.org/a",
        "GET",
        {"Cookie": "session=abc123", "Authorization": "Bearer dummy-token"},
        "",
        "",
        "",
        30,
        1024,
        1024,
        2,
        "",
    )
    assert result["body_bytes"] == b"ok"
    assert len(seen) == 2
    assert seen[0].headers.get("Cookie") == "session=abc123"
    # the cross-origin hop must be anonymous: no cookie, no authorization header
    assert "Cookie" not in seen[1].headers
    assert "Authorization" not in seen[1].headers


async def test_request_core_redirect_bound_enforced(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _response(302, str(request.url), headers={"location": "/loop"})

    _mock_transport(monkeypatch, handler)
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://unmatched.example.org/a",
            "GET",
            {},
            "",
            "",
            "",
            30,
            1024,
            1024,
            0,
            "",
        )
    assert "max_redirects=0" in str(excinfo.value)


def test_check_method() -> None:
    assert check_method("get") == ("GET", None)
    assert check_method("POST") == ("POST", None)
    method, error = check_method("TRACE")
    assert method == "TRACE"
    assert error and "TRACE" in error


def test_clamp_limits() -> None:
    assert clamp_limits(60, 100, 1000, 5) == (60, 100, 1000, 5)
    assert clamp_limits(0, 0, 0, -1) == (1, 1, 1, 0)
    timeout, request_size, size, redirects = clamp_limits(
        http_request.HTTP_TIMEOUT_MAX_S + 1,
        http_request.HTTP_MAX_REQUEST_BYTES_CAP + 1,
        http_request.HTTP_MAX_RESPONSE_BYTES_CAP + 1,
        http_request.HTTP_MAX_REDIRECTS_CAP + 1,
    )
    assert timeout == http_request.HTTP_TIMEOUT_MAX_S
    assert request_size == http_request.HTTP_MAX_REQUEST_BYTES_CAP
    assert size == http_request.HTTP_MAX_RESPONSE_BYTES_CAP
    assert redirects == http_request.HTTP_MAX_REDIRECTS_CAP


def test_resolve_request_body(monkeypatch: pytest.MonkeyPatch) -> None:
    from worker.workflows.http.http_request import resolve_request_body

    assert resolve_request_body("", "") == (None, None)
    assert resolve_request_body("hello", "") == (b"hello", None)
    payload = bytes(range(256))
    assert resolve_request_body("", base64.b64encode(payload).decode()) == (
        payload,
        None,
    )
    body, error = resolve_request_body("text", base64.b64encode(b"bin").decode())
    assert body is None and error and "mutually exclusive" in error
    body, error = resolve_request_body("", "not!valid!base64!")
    assert body is None and error and "not valid base64" in error
    # the decoded-size cap is enforced on the encoded length, before decoding
    calls: list[tuple[Any, ...]] = []
    real_b64decode = base64.b64decode

    def counting_decode(*args: Any, **kwargs: Any) -> bytes:
        calls.append(args)
        return real_b64decode(*args, **kwargs)

    monkeypatch.setattr(base64, "b64decode", counting_decode)
    body, error = resolve_request_body("", base64.b64encode(b"eight-bytes").decode(), 4)
    assert body is None and error and "max_request_bytes=4" in error
    assert calls == []  # rejected without decoding
    body, error = resolve_request_body(
        "", base64.b64encode(b"eight-bytes").decode(), 11
    )
    assert body == b"eight-bytes" and error is None
    assert len(calls) == 1
    body, error = resolve_request_body("way-too-long-text", "", 4)
    assert body is None and error and "max_request_bytes=4" in error


def test_build_request_headers_default_identity() -> None:
    headers = build_request_headers({}, "")
    assert headers["Accept"] == http_request.DEFAULT_ACCEPT
    assert headers["Accept-Language"] == http_request.DEFAULT_ACCEPT_LANGUAGE
    assert "User-Agent" not in headers


def test_build_request_headers_explicit_identity() -> None:
    headers = build_request_headers({"X-Token": "abc"}, "my-client/1.0")
    assert headers["User-Agent"] == "my-client/1.0"
    assert headers["X-Token"] == "abc"
    assert build_request_headers({"Accept": "application/json"}, "")["Accept"] == (
        "application/json"
    )


def test_resolve_profile_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP__FILES__SCHEME", "basic")
    monkeypatch.setenv("HTTP__FILES__USERNAME", "dummy-user-a")
    monkeypatch.setenv("HTTP__FILES__PASSWORD", "dummy-pass-a")
    monkeypatch.setenv("HTTP__FILES__ALLOWED_HOSTS", "files.example.org")
    profile = resolve_profile("files", "https://files.example.org/doc?x=1")
    assert profile.name == "files"
    assert profile.scheme == "basic"
    assert profile.allowed_origins == frozenset({("https", "files.example.org", 443)})


def test_resolve_profile_with_explicit_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP__FILES__SCHEME", "basic")
    monkeypatch.setenv("HTTP__FILES__USERNAME", "dummy-user-a")
    monkeypatch.setenv("HTTP__FILES__PASSWORD", "dummy-pass-a")
    monkeypatch.setenv("HTTP__FILES__ALLOWED_ORIGINS", "http://files.example.org:8080")
    profile = resolve_profile("files", "http://files.example.org:8080/doc")
    assert profile.allowed_origins == frozenset({("http", "files.example.org", 8080)})
    for url in (
        "http://files.example.org/doc",
        "https://files.example.org:8080/doc",
        "http://other.example.org:8080/doc",
    ):
        with pytest.raises(http_request.RequestError) as excinfo:
            resolve_profile("files", url)
        assert "no credentials sent" in str(excinfo.value)


def test_resolve_profile_unknown() -> None:
    with pytest.raises(http_request.RequestError) as excinfo:
        resolve_profile("nope", "https://files.example.org/")
    assert "unknown auth profile" in str(excinfo.value)
    assert "nope" in str(excinfo.value)


def test_resolve_profile_disabled_at_call_time(monkeypatch: pytest.MonkeyPatch) -> None:
    # PASSWORD missing -> disabled at startup, refused at call time with the reason
    monkeypatch.setenv("HTTP__BROKEN__SCHEME", "basic")
    monkeypatch.setenv("HTTP__BROKEN__USERNAME", "dummy-user")
    monkeypatch.setenv("HTTP__BROKEN__ALLOWED_HOSTS", "files.example.org")
    with pytest.raises(http_request.RequestError) as excinfo:
        resolve_profile("broken", "https://files.example.org/")
    message = str(excinfo.value)
    assert "disabled" in message and "HTTP__BROKEN__PASSWORD" in message
    assert "dummy-user" not in message


def test_resolve_profile_origin_mismatch_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HTTP__FILES__SCHEME", "basic")
    monkeypatch.setenv("HTTP__FILES__USERNAME", "dummy-user-a")
    monkeypatch.setenv("HTTP__FILES__PASSWORD", "dummy-pass-a")
    monkeypatch.setenv("HTTP__FILES__ALLOWED_HOSTS", "files.example.org")
    for url in (
        "https://attacker.example/",
        "https://files.example.org.evil.example/",
        "http://files.example.org/",
        "https://files.example.org:8443/",
        "https://files.example.org:invalid/",
    ):
        with pytest.raises(http_request.RequestError) as excinfo:
            resolve_profile("files", url)
        message = str(excinfo.value)
        assert "no credentials sent" in message
        assert "dummy-pass-a" not in message
        assert "dummy-user-a" not in message


def test_encode_body() -> None:
    assert encode_body("<html>ä</html>".encode()) == {
        "body": "<html>ä</html>",
        "body_encoding": "utf-8",
    }
    binary = b"\x89PNG\r\n\x1a\n"
    encoded = encode_body(binary)
    assert encoded["body_encoding"] == "base64"
    assert base64.b64decode(encoded["body"]) == binary


def _response(
    status: int, url: str, content: bytes = b"", headers: dict[str, str] | None = None
) -> httpx.Response:
    request = httpx.Request("GET", url)
    return httpx.Response(
        status, content=content, headers=headers or {}, request=request
    )


def _mock_transport(
    monkeypatch: pytest.MonkeyPatch,
    handler: Callable[[httpx.Request], httpx.Response],
) -> list[httpx.Request]:
    """Routes every httpx.AsyncClient through a MockTransport; returns seen requests."""
    seen: list[httpx.Request] = []

    def on_request(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    real_client = httpx.AsyncClient

    def client_factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(on_request)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    return seen


async def test_request_core_basic_auth_with_profile(
    http_files_profile: None, dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _response(
            200, str(request.url), b"<html>ok</html>", {"content-type": "text/html"}
        )

    seen = _mock_transport(monkeypatch, handler)
    result = await http_request._request_core(
        "https://files.example.org/doc",
        "GET",
        {},
        "",
        "",
        "",
        30,
        1024,
        1024,
        2,
        "files",
    )
    assert result["status"] == 200
    assert result["body_bytes"] == b"<html>ok</html>"
    auth_header = seen[0].headers.get("Authorization", "")
    assert auth_header.startswith("Basic ")
    decoded = base64.b64decode(auth_header.removeprefix("Basic ")).decode()
    assert decoded == "dummy-user-a:dummy-pass-a"


async def test_request_core_anonymous_when_profile_empty(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # regression: empty profile = anonymous request, unchanged behavior
    def handler(request: httpx.Request) -> httpx.Response:
        return _response(200, str(request.url), b"ok")

    seen = _mock_transport(monkeypatch, handler)
    result = await http_request._request_core(
        "https://unmatched.example.org/doc",
        "GET",
        {},
        "",
        "",
        "",
        30,
        1024,
        1024,
        2,
        "",
    )
    assert result["status"] == 200
    assert "Authorization" not in seen[0].headers


@pytest.mark.parametrize(
    "url",
    [
        "https://attacker.example/",
        "http://files.example.org/",
        "https://files.example.org:8443/",
    ],
)
async def test_request_core_profile_on_foreign_origin_sends_nothing(
    url: str,
    http_files_profile: None,
    dns_stub: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may leave the process")

    seen = _mock_transport(monkeypatch, handler)
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            url,
            "GET",
            {},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "files",
        )
    message = str(excinfo.value)
    assert "no credentials sent" in message
    assert "dummy-pass-a" not in message
    assert seen == []


async def test_request_core_credentials_never_in_logs_or_results(
    http_files_profile: None,
    dns_stub: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # audit-style: Authorization header and credentials appear nowhere in logs/results
    def handler(request: httpx.Request) -> httpx.Response:
        return _response(200, str(request.url), b"secret-page")

    _mock_transport(monkeypatch, handler)
    with caplog.at_level("INFO", logger="worker.http_request"):
        result = await http_request.request_inline(
            "https://files.example.org/doc",
            "GET",
            {},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "files",
        )
    assert result["action"] == "fetched"
    assert result["body"] == "secret-page"
    for record in caplog.records:
        assert "dummy-pass-a" not in record.getMessage()
        assert "dummy-user-a" not in record.getMessage()
    assert "dummy-pass-a" not in str(result)


@pytest.mark.parametrize(
    "location",
    [
        "https://other-public.example.org/x",
        "http://files.example.org/x",
        "https://files.example.org:8443/x",
    ],
)
async def test_request_core_cross_origin_redirect_drops_basic_auth(
    location: str,
    http_files_profile: None,
    dns_stub: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/doc":
            return _response(
                302,
                str(request.url),
                headers={"location": location},
            )
        return _response(200, str(request.url), b"ok")

    seen = _mock_transport(monkeypatch, handler)
    result = await http_request._request_core(
        "https://files.example.org/doc",
        "GET",
        {},
        "",
        "",
        "",
        30,
        1024,
        1024,
        2,
        "files",
    )
    assert result["body_bytes"] == b"ok"
    assert len(seen) == 2
    assert seen[0].headers.get("Authorization", "").startswith("Basic ")
    assert "Authorization" not in seen[1].headers


async def test_request_core_disabled_profile_refused_before_any_request(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTP__BROKEN__SCHEME", "basic")
    monkeypatch.setenv("HTTP__BROKEN__USERNAME", "dummy-user")
    monkeypatch.setenv("HTTP__BROKEN__ALLOWED_HOSTS", "files.example.org")

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may leave the process")

    seen = _mock_transport(monkeypatch, handler)
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://files.example.org/doc",
            "GET",
            {},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "broken",
        )
    message = str(excinfo.value)
    assert "disabled" in message
    assert "dummy-user" not in message
    assert seen == []


async def test_request_core_unknown_profile(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may leave the process")

    seen = _mock_transport(monkeypatch, handler)
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://files.example.org/doc",
            "GET",
            {},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "nope",
        )
    assert "unknown auth profile" in str(excinfo.value)
    assert seen == []


async def test_request_core_http_error_status(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _response(404, str(request.url), b"not found")

    _mock_transport(monkeypatch, handler)
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://unmatched.example.org/x",
            "GET",
            {},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "",
        )
    assert "HTTP 404" in str(excinfo.value)


async def test_request_core_size_cap(dns_stub: None, monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _response(200, str(request.url), b"x" * 2048)

    _mock_transport(monkeypatch, handler)
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://unmatched.example.org/x",
            "GET",
            {},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "",
        )
    assert "max_response_bytes=1024" in str(excinfo.value)


async def test_request_core_binary_body_put_is_byte_identical(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = os.urandom(1024 * 1024)  # 1 MiB random binary (dummy data)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PUT"
        assert (
            hashlib.md5(request.content).hexdigest() == hashlib.md5(payload).hexdigest()
        )
        return _response(200, str(request.url), b"stored")

    seen = _mock_transport(monkeypatch, handler)
    result = await http_request._request_core(
        "https://unmatched.example.org/upload",
        "PUT",
        {"Content-Type": "application/octet-stream"},
        "",
        base64.b64encode(payload).decode(),
        "",
        30,
        len(payload),
        1024,
        2,
        "",
    )
    assert result["status"] == 200
    assert seen[0].content == payload


async def test_request_core_rejects_bad_body_before_any_request(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may leave the process")

    seen = _mock_transport(monkeypatch, handler)
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://unmatched.example.org/x",
            "PUT",
            {},
            "text",
            "aGk=",
            "",
            30,
            1024,
            1024,
            2,
            "",
        )
    assert "mutually exclusive" in str(excinfo.value)
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://unmatched.example.org/x",
            "PUT",
            {},
            "",
            "not!base64!",
            "",
            30,
            1024,
            1024,
            2,
            "",
        )
    assert "not valid base64" in str(excinfo.value)
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://unmatched.example.org/x",
            "PUT",
            {},
            "",
            base64.b64encode(b"eight-bytes").decode(),
            "",
            30,
            4,
            1024,
            2,
            "",
        )
    assert "max_request_bytes=4" in str(excinfo.value)
    assert seen == []


async def test_workflow_body_and_body_base64_together_rejected(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    result = await _run(
        temporal_env,
        HttpRequestInput(
            url="https://example.org/x",
            body="text",
            body_base64=base64.b64encode(b"bin").decode(),
        ),
        tmp_path / "calls.txt",
        "test-http-body-exclusive",
    )
    assert result["actions"][0]["action"] == "error"
    assert "mutually exclusive" in result["error"]
    assert (
        not (tmp_path / "calls.txt").exists()
        or not (tmp_path / "calls.txt").read_text().strip()
    )


async def test_workflow_invalid_base64_rejected_before_any_request(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    result = await _run(
        temporal_env,
        HttpRequestInput(url="https://example.org/x", body_base64="not!valid!base64!"),
        tmp_path / "calls.txt",
        "test-http-bad-base64",
    )
    assert result["actions"][0]["action"] == "error"
    assert "not valid base64" in result["error"]
    assert (
        not (tmp_path / "calls.txt").exists()
        or not (tmp_path / "calls.txt").read_text().strip()
    )


async def test_workflow_request_body_over_cap_rejected(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    result = await _run(
        temporal_env,
        HttpRequestInput(
            url="https://example.org/x",
            body_base64=base64.b64encode(b"eight-bytes").decode(),
            max_request_bytes=4,
        ),
        tmp_path / "calls.txt",
        "test-http-body-cap",
    )
    assert result["actions"][0]["action"] == "error"
    assert "max_request_bytes=4" in result["error"]
    assert (
        not (tmp_path / "calls.txt").exists()
        or not (tmp_path / "calls.txt").read_text().strip()
    )


async def test_workflow_binary_body_crosses_activity_boundary_json_safe(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    # Regression test: raw bytes are not JSON-serializable across the activity
    # boundary (PydanticSerializationError on non-UTF-8 payloads), so the workflow
    # must pass the body as strings; the activity decodes them inside.
    record = tmp_path / "calls.txt"
    payload = os.urandom(128)  # contains non-UTF-8 bytes (dummy data)
    payload_b64 = base64.b64encode(payload).decode()

    @workflows.activity(name="http-request-inline")
    async def fake_inline(
        url: str,
        method: str,
        headers: dict[str, str],
        body: str,
        body_base64: str,
        user_agent: str,
        timeout_s: int,
        max_request_bytes: int,
        max_response_bytes: int,
        max_redirects: int,
        profile: str,
        apply_changes: bool = True,
    ) -> dict[str, Any]:
        assert body_base64 == payload_b64
        decoded = base64.b64decode(body_base64, validate=True)
        _write_call(
            record,
            f"inline {method} {url} body_md5={hashlib.md5(decoded).hexdigest()}",
        )
        return {"action": "fetched", "url": url, "status": 200, "size": 3}

    async with create_test_worker(
        temporal_env, [HttpRequestWorkflow], activities=[fake_inline]
    ):
        raw = await temporal_env.client.execute_workflow(
            HttpRequestWorkflow.run,
            HttpRequestInput(
                url="https://example.org/up",
                method="PUT",
                body_base64=payload_b64,
            ),
            id="test-http-binary-body",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw
    assert result["actions"][0]["action"] == "fetched"
    assert (
        record.read_text()
        .strip()
        .endswith(f"body_md5={hashlib.md5(payload).hexdigest()}")
    )


async def test_request_inline_activity(dns_stub: None, monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _response(
            200,
            str(request.url),
            b"<html>full page</html>",
            {"content-type": "text/html; charset=utf-8"},
        )

    _mock_transport(monkeypatch, handler)
    result = await request_inline(
        "https://unmatched.example.org/", "GET", {}, "", "", "", 30, 1024, 1024, 2, ""
    )
    assert result["action"] == "fetched"
    assert result["body"] == "<html>full page</html>"
    assert result["body_encoding"] == "utf-8"
    assert result["size"] == len("<html>full page</html>")


async def test_request_inline_activity_too_large(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(http_request, "HTTP_MAX_INLINE_BYTES", 4)

    def handler(request: httpx.Request) -> httpx.Response:
        return _response(200, str(request.url), b"12345678")

    _mock_transport(monkeypatch, handler)
    with pytest.raises(http_request.RequestError) as excinfo:
        await request_inline(
            "https://unmatched.example.org/",
            "GET",
            {},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "",
        )
    assert "output_path" in str(excinfo.value)


def _write_call(record_path: Path, line: str) -> None:
    with open(record_path, "a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _make_fakes(record_path: Path) -> list[Any]:
    @workflows.activity(name="http-request-inline")
    async def fake_inline(
        url: str,
        method: str,
        headers: dict[str, str],
        body: str,
        body_base64: str,
        user_agent: str,
        timeout_s: int,
        max_request_bytes: int,
        max_response_bytes: int,
        max_redirects: int,
        profile: str,
        apply_changes: bool = True,
    ) -> dict[str, Any]:
        _write_call(record_path, f"inline {method} {url} profile={profile}")
        return {
            "action": "fetched" if apply_changes else "planned",
            "url": url,
            "status": 200,
            "final_url": url,
            "content_type": "text/html",
            "size": 3,
            "body": "abc",
            "body_encoding": "utf-8",
        }

    @workflows.activity(name="http-request-to-file")
    async def fake_to_file(
        url: str,
        method: str,
        headers: dict[str, str],
        body: str,
        body_base64: str,
        user_agent: str,
        timeout_s: int,
        max_request_bytes: int,
        max_response_bytes: int,
        max_redirects: int,
        profile: str,
        output_path: str,
        apply_changes: bool = True,
        connector: str = "",
    ) -> dict[str, Any]:
        _write_call(
            record_path, f"file {method} {url} -> {output_path} via {connector}"
        )
        return {
            "action": "written" if apply_changes else "planned",
            "url": url,
            "status": 200,
            "final_url": url,
            "content_type": "application/octet-stream",
            "size": 3,
            "output": output_path,
        }

    return [fake_inline, fake_to_file]


async def _run(
    temporal_env: WorkflowEnvironment,
    wf_input: HttpRequestInput,
    record_path: Path,
    run_id: str,
) -> Any:
    fakes = _make_fakes(record_path)
    async with create_test_worker(
        temporal_env, [HttpRequestWorkflow], activities=fakes
    ):
        raw = await temporal_env.client.execute_workflow(
            HttpRequestWorkflow.run,
            wf_input,
            id=run_id,
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        return raw["result"] if isinstance(raw, dict) and "result" in raw else raw


async def test_workflow_inline_dispatch(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    record = tmp_path / "calls.txt"
    result = await _run(
        temporal_env,
        HttpRequestInput(url="https://example.org/page"),
        record,
        "test-http-inline",
    )
    assert result["actions"][0]["action"] == "fetched"
    assert result["actions"][0]["body"] == "abc"
    assert record.read_text().strip() == "inline GET https://example.org/page profile="


async def test_workflow_file_mode_dispatch(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    record = tmp_path / "calls.txt"
    result = await _run(
        temporal_env,
        HttpRequestInput(url="https://example.org/bin", output_path="/D/file.bin"),
        record,
        "test-http-file",
    )
    assert result["actions"][0]["action"] == "written"
    assert result["actions"][0]["output"] == "/D/file.bin"
    assert (
        record.read_text().strip()
        == "file GET https://example.org/bin -> /D/file.bin via nextcloud"
    )


async def test_workflow_dry_run_never_writes_to_output_path(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    # apply_changes=false: the request runs, but nothing is written to
    # output_path - plan/report only (action "planned", applied false)
    record = tmp_path / "calls.txt"
    result = await _run(
        temporal_env,
        HttpRequestInput(
            url="https://example.org/bin",
            output_path="/D/file.bin",
            apply_changes=False,
        ),
        record,
        "test-http-dry-file",
    )
    assert result["applied"] is False
    assert result["kind"] == "request"
    assert result["target"] == "https://example.org/bin"
    assert result["actions"][0]["action"] == "planned"
    assert result["actions"][0]["output"] == "/D/file.bin"


async def test_workflow_dry_run_inline_is_planned(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    record = tmp_path / "calls.txt"
    result = await _run(
        temporal_env,
        HttpRequestInput(url="https://example.org/page", apply_changes=False),
        record,
        "test-http-dry-inline",
    )
    assert result["applied"] is False
    assert result["actions"][0]["action"] == "planned"
    assert result["actions"][0]["body"] == "abc"


async def test_workflow_invalid_url(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    result = await _run(
        temporal_env,
        HttpRequestInput(url="ftp://example.org/x"),
        tmp_path / "calls.txt",
        "test-http-bad-url",
    )
    assert result["actions"][0]["action"] == "error"
    assert "http or https" in result["error"]


async def test_workflow_invalid_method(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    result = await _run(
        temporal_env,
        HttpRequestInput(url="https://example.org/", method="TRACE"),
        tmp_path / "calls.txt",
        "test-http-bad-method",
    )
    assert result["actions"][0]["action"] == "error"
    assert "unsupported method" in result["error"]


async def test_workflow_unknown_connector(
    temporal_env: WorkflowEnvironment, tmp_path: Path
) -> None:
    result = await _run(
        temporal_env,
        HttpRequestInput(
            url="https://example.org/bin", output_path="/D/f.bin", connector="nope"
        ),
        tmp_path / "calls.txt",
        "test-http-bad-connector",
    )
    assert result["actions"][0]["action"] == "error"
    assert "unknown connector" in result["error"]


async def test_workflow_activity_failure_becomes_error(
    temporal_env: WorkflowEnvironment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    @workflows.activity(name="http-request-inline")
    async def failing(
        url: str,
        method: str,
        headers: dict[str, str],
        body: str,
        body_base64: str,
        user_agent: str,
        timeout_s: int,
        max_request_bytes: int,
        max_response_bytes: int,
        max_redirects: int,
        profile: str,
        apply_changes: bool = True,
    ) -> dict[str, Any]:
        raise http_request.RequestError(
            "auth profile `files` is not allowed for host 'attacker.example'"
        )

    async with create_test_worker(
        temporal_env, [HttpRequestWorkflow], activities=[failing]
    ):
        raw = await temporal_env.client.execute_workflow(
            HttpRequestWorkflow.run,
            HttpRequestInput(url="https://files.example.org/x", profile="files"),
            id="test-http-activity-error",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw
    assert result["actions"][0]["action"] == "error"
    assert "auth profile `files` is not allowed for host" in result["error"]
    assert "dummy" not in result["error"]


def test_workflow_registered_name() -> None:
    definition = workflows.get_workflow_definition(HttpRequestWorkflow)
    assert definition.name == "http-request"


WEBDAV_MULTISTATUS = (
    b'<?xml version="1.0" encoding="utf-8"?>'
    b'<d:multistatus xmlns:d="DAV:"><d:response><d:href>/folder/</d:href></d:response></d:multistatus>'
)


async def test_request_core_propfind_returns_raw_207_multistatus(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 207 Multi-Status XML is passed through raw, never parsed into a listing
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PROPFIND"
        assert request.headers.get("Depth") == "1"
        return _response(
            207,
            str(request.url),
            WEBDAV_MULTISTATUS,
            {"content-type": "application/xml; charset=utf-8"},
        )

    _mock_transport(monkeypatch, handler)
    result = await http_request._request_core(
        "https://dav.example.org/folder",
        "PROPFIND",
        {"Depth": "1"},
        "",
        "",
        "",
        30,
        1024,
        1024,
        2,
        "",
    )
    assert result["status"] == 207
    assert result["body_bytes"] == WEBDAV_MULTISTATUS


async def test_request_core_all_webdav_methods_dispatched(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.method)
        if request.method in ("MKCOL", "COPY", "MOVE", "LOCK"):
            return _response(201, str(request.url))
        return _response(204, str(request.url))

    _mock_transport(monkeypatch, handler)
    for method in ("PROPFIND", "PROPPATCH", "MKCOL", "COPY", "MOVE", "LOCK", "UNLOCK"):
        headers = (
            {"Destination": "https://dav.example.org/dst"}
            if method in ("COPY", "MOVE")
            else {}
        )
        await http_request._request_core(
            "https://dav.example.org/src",
            method,
            headers,
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "",
        )
    assert seen == ["PROPFIND", "PROPPATCH", "MKCOL", "COPY", "MOVE", "LOCK", "UNLOCK"]


async def test_request_core_webdav_headers_pass_through_unchanged(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "COPY"
        assert request.headers.get("Depth") == "infinity"
        assert request.headers.get("Destination") == "https://dav.example.org/dst.pdf"
        assert request.headers.get("Overwrite") == "F"
        assert request.headers.get("If") == "(<opaquelocktoken:abc>)"
        assert request.headers.get("Timeout") == "Second-60"
        return _response(201, str(request.url))

    _mock_transport(monkeypatch, handler)
    await http_request._request_core(
        "https://dav.example.org/src.pdf",
        "COPY",
        {
            "Depth": "infinity",
            "Destination": "https://dav.example.org/dst.pdf",
            "Overwrite": "F",
            "If": "(<opaquelocktoken:abc>)",
            "Timeout": "Second-60",
        },
        "",
        "",
        "",
        30,
        1024,
        1024,
        2,
        "",
    )


async def test_request_core_copy_move_validate_destination_egress(
    dns_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may leave the process")

    seen = _mock_transport(monkeypatch, handler)
    # non-public destination (cloud metadata) -> refused before any request
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://dav.example.org/src.pdf",
            "COPY",
            {"Destination": "http://169.254.169.254/latest/meta-data/"},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "",
        )
    assert "not a public, globally routable address" in str(excinfo.value)
    assert seen == []
    # destination host not in the egress allowlist -> refused before any request
    monkeypatch.setattr(
        http_request, "HTTP_REQUEST_ALLOWED_HOSTS", frozenset({"dav.example.org"})
    )
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://dav.example.org/src.pdf",
            "MOVE",
            {"Destination": "https://other-public.example.org/x"},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "",
        )
    assert "HTTP_REQUEST_ALLOWED_HOSTS" in str(excinfo.value)
    assert seen == []
    # missing Destination -> clean error before any request
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://dav.example.org/src.pdf",
            "COPY",
            {},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "",
        )
    assert "Destination" in str(excinfo.value)
    assert seen == []


def test_check_method_lists_webdav_methods_in_rejection() -> None:
    method, error = check_method("TRACE")
    assert method == "TRACE"
    assert error is not None
    for webdav in ("PROPFIND", "PROPPATCH", "MKCOL", "COPY", "MOVE", "LOCK", "UNLOCK"):
        assert webdav in error
    for webdav in ("PROPFIND", "MKCOL", "LOCK"):
        assert check_method(webdav.lower()) == (webdav, None)


async def test_pinned_backend_connects_to_validated_public_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """connect_tcp resolves once and connects to the validated public address (#203)."""
    from httpcore._backends.anyio import AnyIOBackend

    monkeypatch.setattr(
        http_request, "_resolve_host", lambda host, port: ["93.184.216.34"]
    )
    captured: dict[str, Any] = {}

    async def fake_connect(
        self: Any,
        host: str,
        port: int,
        timeout: Any = None,
        local_address: Any = None,
        socket_options: Any = None,
    ) -> Any:
        captured["host"] = host
        return "stream"

    monkeypatch.setattr(AnyIOBackend, "connect_tcp", fake_connect)
    backend: Any = http_request._public_ip_network_backend()
    assert await backend.connect_tcp("rebind.example", 443) == "stream"
    assert captured["host"] == "93.184.216.34"


async def test_pinned_backend_rejects_private_dns_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rebinding answer with any non-public address blocks the connection (#203)."""
    import httpcore
    from httpcore._backends.anyio import AnyIOBackend

    monkeypatch.setattr(
        http_request,
        "_resolve_host",
        lambda host, port: ["93.184.216.34", "10.0.0.5"],
    )

    async def fake_connect(
        self: Any,
        host: str,
        port: int,
        timeout: Any = None,
        local_address: Any = None,
        socket_options: Any = None,
    ) -> Any:
        raise AssertionError("must not connect to a non-public answer")

    monkeypatch.setattr(AnyIOBackend, "connect_tcp", fake_connect)
    backend: Any = http_request._public_ip_network_backend()
    with pytest.raises(httpcore.ConnectError, match="non-public"):
        await backend.connect_tcp("rebind.example", 443)


async def test_pinned_backend_rejects_non_public_ip_literal() -> None:
    """Non-public IP literals are refused before any connection attempt (#203)."""
    import httpcore

    backend: Any = http_request._public_ip_network_backend()
    with pytest.raises(httpcore.ConnectError, match="not a public"):
        await backend.connect_tcp("169.254.169.254", 443)
