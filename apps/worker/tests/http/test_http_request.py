"""Tests for the http-request workflow (Stateless Request): pure helpers, auth paths, faked runs."""

import base64
import hashlib
import os
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from worker.workflows.http import http_request
from worker.workflows.http.http_request import (
    HttpRequestInput,
    HttpRequestWorkflow,
    build_request_headers,
    check_method,
    clamp_limits,
    encode_body,
    ensure_public_target,
    find_origin,
    parse_origin_mapping,
    read_credential,
    request_inline,
    validate_url,
)

pytestmark = pytest.mark.integration

DUMMY_MAPPING = """
origins:
  - alias: origin-a
    match: "https://files.example.org/"
    scheme: basic
    username_env: HTTP_ORIGIN_A_USERNAME
    password_env: HTTP_ORIGIN_A_PASSWORD
  - alias: origin-b
    match: "https://portal.example.org/"
    scheme: form
    form_url: "https://portal.example.org/login"
    username_field: username
    password_field: password
    username_env: HTTP_ORIGIN_B_USERNAME
    password_env: HTTP_ORIGIN_B_PASSWORD
"""


@pytest.fixture
def origins_config(tmp_path, monkeypatch):
    """Writes the dummy origin mapping to a temp file and points the module at it.

    Also stubs DNS resolution to one public address, so the egress guard runs
    hermetically (no request or lookup leaves the test process).
    """
    config = tmp_path / "http-origins.yaml"
    config.write_text(DUMMY_MAPPING, encoding="utf-8")
    monkeypatch.setattr(http_request, "HTTP_ORIGINS_CONFIG", str(config))
    monkeypatch.setattr(
        http_request, "_resolve_host", lambda host, port: ["93.184.216.34"]
    )
    return config


@pytest.fixture
def dummy_credentials(monkeypatch):
    """Dummy credential store in env vars (values never appear in errors)."""
    monkeypatch.setenv("HTTP_ORIGIN_A_USERNAME", "dummy-user-a")
    monkeypatch.setenv("HTTP_ORIGIN_A_PASSWORD", "dummy-pass-a")
    monkeypatch.setenv("HTTP_ORIGIN_B_USERNAME", "dummy-user-b")
    monkeypatch.setenv("HTTP_ORIGIN_B_PASSWORD", "dummy-pass-b")


def test_validate_url():
    assert validate_url("https://example.org/page") is None
    assert validate_url("http://example.org") is None
    assert validate_url("ftp://example.org/x") is not None
    assert validate_url("example.org/no-scheme") is not None
    assert validate_url("https://") is not None


def test_safe_url_strips_query_and_fragment():
    from worker.workflows.http.http_request import _safe_url

    assert (
        _safe_url("https://files.example.org/dl?sig=dummy-secret&x=1#frag")
        == "https://files.example.org/dl"
    )
    assert _safe_url("https://example.org") == "https://example.org"


def test_validate_url_error_never_contains_query_string():
    error = validate_url("ftp://example.org/x?sig=dummy-secret")
    assert error is not None
    assert "dummy-secret" not in error


async def test_request_core_error_and_result_never_contain_query_string(
    origins_config, monkeypatch, caplog
):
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


def test_validate_url_rejects_non_public_ip_literals():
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


async def test_ensure_public_target():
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


async def test_ensure_public_target_allowlist(monkeypatch):
    public = lambda host, port: ["93.184.216.34"]
    monkeypatch.setattr(
        http_request, "HTTP_REQUEST_ALLOWED_HOSTS", frozenset({"allowed.example.org"})
    )
    await ensure_public_target("https://allowed.example.org/", resolver=public)
    with pytest.raises(http_request.RequestError) as excinfo:
        await ensure_public_target("https://other.example.org/", resolver=public)
    assert "HTTP_REQUEST_ALLOWED_HOSTS" in str(excinfo.value)


async def test_request_core_redirect_to_internal_target_blocked(
    origins_config, monkeypatch
):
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
    origins_config, monkeypatch
):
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
    origins_config, monkeypatch
):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/a":
            return _response(302, str(request.url), headers={"location": "/b"})
        assert request.headers.get("Cookie") == "session=abc123"
        assert request.headers.get("Authorization") == "Bearer dummy-token"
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
    assert seen[1].headers.get("Cookie") == "session=abc123"


async def test_request_core_cross_origin_redirect_strips_credentials(
    origins_config, monkeypatch
):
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


async def test_request_core_redirect_bound_enforced(origins_config, monkeypatch):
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


def test_check_method():
    assert check_method("get") == ("GET", None)
    assert check_method("POST") == ("POST", None)
    method, error = check_method("TRACE")
    assert method == "TRACE"
    assert error and "TRACE" in error


def test_clamp_limits():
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


def test_resolve_request_body(monkeypatch):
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
    calls = []
    real_b64decode = base64.b64decode

    def counting_decode(*args, **kwargs):
        calls.append(args)
        return real_b64decode(*args, **kwargs)

    monkeypatch.setattr(http_request.base64, "b64decode", counting_decode)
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


def test_build_request_headers_default_identity():
    headers = build_request_headers({}, "")
    assert headers["Accept"] == http_request.DEFAULT_ACCEPT
    assert headers["Accept-Language"] == http_request.DEFAULT_ACCEPT_LANGUAGE
    assert "User-Agent" not in headers


def test_build_request_headers_explicit_identity():
    headers = build_request_headers({"X-Token": "abc"}, "my-client/1.0")
    assert headers["User-Agent"] == "my-client/1.0"
    assert headers["X-Token"] == "abc"
    assert build_request_headers({"Accept": "application/json"}, "")["Accept"] == (
        "application/json"
    )


def test_parse_origin_mapping_valid():
    origins = parse_origin_mapping(DUMMY_MAPPING)
    assert [entry["alias"] for entry in origins] == ["origin-a", "origin-b"]
    assert origins[1]["form_url"] == "https://portal.example.org/login"


def test_parse_origin_mapping_invalid():
    with pytest.raises(http_request.RequestError):
        parse_origin_mapping("not: a mapping with origins")
    with pytest.raises(http_request.RequestError):
        parse_origin_mapping(
            "origins:\n  - alias: x\n    match: https://x/\n    scheme: weird\n    username_env: U\n    password_env: P\n"
        )
    with pytest.raises(http_request.RequestError):
        parse_origin_mapping(
            "origins:\n  - alias: x\n    match: https://x/\n    scheme: form\n    username_env: U\n    password_env: P\n"
        )


def test_find_origin():
    origins = parse_origin_mapping(DUMMY_MAPPING)
    assert find_origin(origins, "https://files.example.org/f", "") is origins[0]
    assert find_origin(origins, "https://other.example.org/", "") is None
    assert find_origin(origins, "https://portal.example.org/home", "") is origins[1]
    with pytest.raises(http_request.RequestError) as excinfo:
        find_origin(origins, "https://x.example.org/", "origin-z")
    assert "origin-z" in str(excinfo.value)


def test_find_origin_auto_match_never_matches_lookalike_hosts():
    # mapping entry without trailing slash: a raw prefix match would leak to lookalikes
    mapping = """
origins:
  - alias: origin-a
    match: "https://files.example.org"
    scheme: basic
    username_env: HTTP_ORIGIN_A_USERNAME
    password_env: HTTP_ORIGIN_A_PASSWORD
"""
    origins = parse_origin_mapping(mapping)
    assert find_origin(origins, "https://files.example.org/f", "") is origins[0]
    assert find_origin(origins, "https://files.example.org:443/f", "") is origins[0]
    for url in (
        "https://files.example.org.evil.example/f",
        "https://files.example.org@evil.example/f",
        "http://files.example.org/f",  # different scheme
        "https://files.example.org:8443/f",  # different port
    ):
        assert find_origin(origins, url, "") is None, url


def test_find_origin_explicit_alias_bound_to_origin():
    origins = parse_origin_mapping(DUMMY_MAPPING)
    # alias bound to its own origin works, any path and any port-default scheme
    assert find_origin(origins, "https://files.example.org/f", "origin-a") is origins[0]
    assert (
        find_origin(origins, "https://portal.example.org/home", "origin-b")
        is origins[1]
    )
    # an explicit alias must never apply to a different URL: no credentials may leak
    for url in (
        "https://anything.example.org/",
        "https://files.example.org.evil.example/",
        "http://files.example.org/",  # different scheme
        "https://files.example.org:8443/",  # different port
    ):
        with pytest.raises(http_request.RequestError) as excinfo:
            find_origin(origins, url, "origin-a")
        message = str(excinfo.value)
        assert "origin-a" in message and "no credentials sent" in message


async def test_request_core_explicit_alias_on_foreign_url_sends_nothing(
    origins_config, dummy_credentials, monkeypatch
):
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may leave the process")

    _mock_transport(monkeypatch, handler)
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://attacker.example/",
            "GET",
            {},
            "",
            "",
            "",
            30,
            1024,
            1024,
            2,
            "origin-a",
        )
    message = str(excinfo.value)
    assert "no credentials sent" in message
    assert "dummy-pass-a" not in message


def test_read_credential(monkeypatch):
    monkeypatch.setenv("DUMMY_CRED", "s3cr3t-value")
    assert read_credential("DUMMY_CRED", "origin-a") == "s3cr3t-value"
    monkeypatch.delenv("DUMMY_CRED")
    with pytest.raises(http_request.RequestError) as excinfo:
        read_credential("DUMMY_CRED", "origin-a")
    message = str(excinfo.value)
    assert "origin-a" in message and "DUMMY_CRED" in message
    assert "s3cr3t-value" not in message


def test_encode_body():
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


def _mock_transport(monkeypatch, handler) -> list[httpx.Request]:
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


async def test_request_core_basic_auth(origins_config, dummy_credentials, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return _response(
            200, str(request.url), b"<html>ok</html>", {"content-type": "text/html"}
        )

    seen = _mock_transport(monkeypatch, handler)
    result = await http_request._request_core(
        "https://files.example.org/doc", "GET", {}, "", "", "", 30, 1024, 1024, 2, ""
    )
    assert result["status"] == 200
    assert result["body_bytes"] == b"<html>ok</html>"
    auth_header = seen[0].headers.get("Authorization", "")
    assert auth_header.startswith("Basic ")
    decoded = base64.b64decode(auth_header.removeprefix("Basic ")).decode()
    assert decoded == "dummy-user-a:dummy-pass-a"


async def test_request_core_cross_origin_redirect_drops_basic_auth(
    origins_config, dummy_credentials, monkeypatch
):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "files.example.org":
            return _response(
                302,
                str(request.url),
                headers={"location": "https://other-public.example.org/x"},
            )
        return _response(200, str(request.url), b"ok")

    seen = _mock_transport(monkeypatch, handler)
    result = await http_request._request_core(
        "https://files.example.org/doc", "GET", {}, "", "", "", 30, 1024, 1024, 2, ""
    )
    assert result["body_bytes"] == b"ok"
    assert len(seen) == 2
    assert seen[0].headers.get("Authorization", "").startswith("Basic ")
    assert "Authorization" not in seen[1].headers


async def test_request_core_form_login_single_use(
    origins_config, dummy_credentials, monkeypatch
):
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://portal.example.org/login":
            assert request.method == "POST"
            body = request.content.decode()
            assert "username=dummy-user-b" in body and "password=dummy-pass-b" in body
            return _response(
                302, str(request.url), headers={"set-cookie": "session=abc123; Path=/"}
            )
        assert request.headers.get("Cookie") == "session=abc123"
        return _response(200, str(request.url), b"portal page")

    seen = _mock_transport(monkeypatch, handler)
    result = await http_request._request_core(
        "https://portal.example.org/home", "GET", {}, "", "", "", 30, 1024, 1024, 2, ""
    )
    assert result["body_bytes"] == b"portal page"
    assert len(seen) == 2  # fresh login per fetch, exactly one login + one retrieval
    assert "Cookie" not in str(result)


async def test_request_core_form_login_rejected_is_credential_free(
    origins_config, dummy_credentials, monkeypatch
):
    def handler(request: httpx.Request) -> httpx.Response:
        return _response(403, str(request.url))

    _mock_transport(monkeypatch, handler)
    with pytest.raises(http_request.RequestError) as excinfo:
        await http_request._request_core(
            "https://portal.example.org/home",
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
    message = str(excinfo.value)
    assert "authentication rejected for alias `origin-b`" in message
    assert "dummy-pass-b" not in message and "abc123" not in message


async def test_request_core_missing_credential(origins_config, monkeypatch):
    monkeypatch.delenv("HTTP_ORIGIN_A_USERNAME", raising=False)
    monkeypatch.delenv("HTTP_ORIGIN_A_PASSWORD", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may leave the process")

    _mock_transport(monkeypatch, handler)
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
            "origin-a",
        )
    assert "origin-a" in str(excinfo.value)


async def test_request_core_unknown_alias(origins_config, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may leave the process")

    _mock_transport(monkeypatch, handler)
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
    assert "unknown auth alias" in str(excinfo.value)


async def test_request_core_http_error_status(origins_config, monkeypatch):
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


async def test_request_core_size_cap(origins_config, monkeypatch):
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
    origins_config, monkeypatch
):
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
    origins_config, monkeypatch
):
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


async def test_workflow_body_and_body_base64_together_rejected(temporal_env, tmp_path):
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
    assert result["action"] == "error"
    assert "mutually exclusive" in result["error"]
    assert (
        not (tmp_path / "calls.txt").exists()
        or not (tmp_path / "calls.txt").read_text().strip()
    )


async def test_workflow_invalid_base64_rejected_before_any_request(
    temporal_env, tmp_path
):
    result = await _run(
        temporal_env,
        HttpRequestInput(url="https://example.org/x", body_base64="not!valid!base64!"),
        tmp_path / "calls.txt",
        "test-http-bad-base64",
    )
    assert result["action"] == "error"
    assert "not valid base64" in result["error"]
    assert (
        not (tmp_path / "calls.txt").exists()
        or not (tmp_path / "calls.txt").read_text().strip()
    )


async def test_workflow_request_body_over_cap_rejected(temporal_env, tmp_path):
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
    assert result["action"] == "error"
    assert "max_request_bytes=4" in result["error"]
    assert (
        not (tmp_path / "calls.txt").exists()
        or not (tmp_path / "calls.txt").read_text().strip()
    )


async def test_workflow_binary_body_crosses_activity_boundary_json_safe(
    temporal_env, tmp_path
):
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
        auth_alias: str,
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
    assert result["action"] == "fetched"
    assert (
        record.read_text()
        .strip()
        .endswith(f"body_md5={hashlib.md5(payload).hexdigest()}")
    )


async def test_request_inline_activity(origins_config, monkeypatch):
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


async def test_request_inline_activity_too_large(origins_config, monkeypatch):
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


def _write_call(record_path, line):
    with open(record_path, "a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _make_fakes(record_path):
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
        auth_alias: str,
    ) -> dict[str, Any]:
        _write_call(record_path, f"inline {method} {url} alias={auth_alias}")
        return {
            "action": "fetched",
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
        auth_alias: str,
        output_path: str,
        connector: str = "",
    ) -> dict[str, Any]:
        _write_call(
            record_path, f"file {method} {url} -> {output_path} via {connector}"
        )
        return {
            "action": "written",
            "url": url,
            "status": 200,
            "final_url": url,
            "content_type": "application/octet-stream",
            "size": 3,
            "to": output_path,
        }

    return [fake_inline, fake_to_file]


async def _run(temporal_env, wf_input, record_path, run_id):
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


async def test_workflow_inline_dispatch(temporal_env, tmp_path):
    record = tmp_path / "calls.txt"
    result = await _run(
        temporal_env,
        HttpRequestInput(url="https://example.org/page"),
        record,
        "test-http-inline",
    )
    assert result["action"] == "fetched"
    assert result["body"] == "abc"
    assert record.read_text().strip() == "inline GET https://example.org/page alias="


async def test_workflow_file_mode_dispatch(temporal_env, tmp_path):
    record = tmp_path / "calls.txt"
    result = await _run(
        temporal_env,
        HttpRequestInput(url="https://example.org/bin", output_path="/D/file.bin"),
        record,
        "test-http-file",
    )
    assert result["action"] == "written"
    assert result["to"] == "/D/file.bin"
    assert (
        record.read_text().strip()
        == "file GET https://example.org/bin -> /D/file.bin via nextcloud"
    )


async def test_workflow_invalid_url(temporal_env, tmp_path):
    result = await _run(
        temporal_env,
        HttpRequestInput(url="ftp://example.org/x"),
        tmp_path / "calls.txt",
        "test-http-bad-url",
    )
    assert result["action"] == "error"
    assert "http or https" in result["error"]


async def test_workflow_invalid_method(temporal_env, tmp_path):
    result = await _run(
        temporal_env,
        HttpRequestInput(url="https://example.org/", method="TRACE"),
        tmp_path / "calls.txt",
        "test-http-bad-method",
    )
    assert result["action"] == "error"
    assert "unsupported method" in result["error"]


async def test_workflow_unknown_connector(temporal_env, tmp_path):
    result = await _run(
        temporal_env,
        HttpRequestInput(
            url="https://example.org/bin", output_path="/D/f.bin", connector="nope"
        ),
        tmp_path / "calls.txt",
        "test-http-bad-connector",
    )
    assert result["action"] == "error"
    assert "unknown connector" in result["error"]


async def test_workflow_activity_failure_becomes_error(
    temporal_env, tmp_path, monkeypatch
):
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
        auth_alias: str,
    ) -> dict[str, Any]:
        raise http_request.RequestError("authentication rejected for alias `origin-a`")

    async with create_test_worker(
        temporal_env, [HttpRequestWorkflow], activities=[failing]
    ):
        raw = await temporal_env.client.execute_workflow(
            HttpRequestWorkflow.run,
            HttpRequestInput(url="https://files.example.org/x", auth_alias="origin-a"),
            id="test-http-activity-error",
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        result = raw["result"] if isinstance(raw, dict) and "result" in raw else raw
    assert result["action"] == "error"
    assert "authentication rejected for alias `origin-a`" in result["error"]
    assert "dummy" not in result["error"]


def test_workflow_registered_name():
    definition = workflows.get_workflow_definition(HttpRequestWorkflow)
    assert definition.name == "http-request"


def test_deploy_origin_mapping_is_valid_and_secret_free():
    repo_root = Path(__file__).resolve().parents[4]
    text = (repo_root / "deploy" / "http-origins.yaml").read_text(encoding="utf-8")
    origins = parse_origin_mapping(text)
    assert [entry["alias"] for entry in origins] == ["origin-a", "origin-b"]
    assert [entry["scheme"] for entry in origins] == ["basic", "form"]
    # the mapping names environment variables only; no credential value appears anywhere
    import re as _re

    for entry in origins:
        assert _re.fullmatch(r"[A-Z][A-Z0-9_]*", str(entry["username_env"]))
        assert _re.fullmatch(r"[A-Z][A-Z0-9_]*", str(entry["password_env"]))
