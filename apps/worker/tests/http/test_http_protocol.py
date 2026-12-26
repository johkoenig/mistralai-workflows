# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Real loopback protocol tests for HTTP origin-bound credentials."""

import base64
import os
import subprocess
import threading
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from worker.workflows.http import http_request

pytestmark = pytest.mark.protocol


class _Handler(BaseHTTPRequestHandler):
    server: "_ProtocolServer"

    def do_GET(self) -> None:
        self.server.requests.append((self.path, self.headers.get("Authorization")))
        port = self.server.server_address[1]
        if self.path == "/redirect-same":
            self._respond(302, b"", {"Location": f"http://127.0.0.1:{port}/final"})
        elif self.path == "/redirect-cross":
            self._respond(302, b"", {"Location": f"http://localhost:{port}/final"})
        elif self.path.startswith("/error"):
            self._respond(500, b"server-error")
        else:
            self._respond(200, b"protocol-ok")

    def _respond(
        self, status: int, body: bytes, headers: dict[str, str] | None = None
    ) -> None:
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format_string: str, *args: object) -> None:
        return None


class _ProtocolServer(ThreadingHTTPServer):
    daemon_threads = True
    server_address: tuple[str, int]

    def __init__(self) -> None:
        self.requests: list[tuple[str, str | None]] = []
        super().__init__(("127.0.0.1", 0), _Handler)


@pytest.fixture
def protocol_server(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[_ProtocolServer, None, None]:
    server = _ProtocolServer()
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.01},
        daemon=True,
    )
    thread.start()

    async def allow_loopback(url: str) -> None:
        return None

    monkeypatch.setattr(http_request, "ensure_public_target", allow_loopback)
    monkeypatch.setattr(http_request, "_pinned_transport", httpx.AsyncHTTPTransport)
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    assert not thread.is_alive()


def _configure_profile(monkeypatch: pytest.MonkeyPatch, origin: str) -> None:
    monkeypatch.setenv("HTTP__FILES__SCHEME", "basic")
    monkeypatch.setenv("HTTP__FILES__USERNAME", "dummy-user")
    monkeypatch.setenv("HTTP__FILES__PASSWORD", "dummy-pass")
    monkeypatch.setenv("HTTP__FILES__ALLOWED_ORIGINS", origin)
    monkeypatch.delenv("HTTP__FILES__ALLOWED_HOSTS", raising=False)


async def _request(url: str) -> dict[str, object]:
    return await http_request._request_core(
        url,
        "GET",
        {},
        "",
        "",
        "",
        5,
        1024,
        1024,
        2,
        "files",
    )


def _basic_header() -> str:
    token = base64.b64encode(b"dummy-user:dummy-pass").decode("ascii")
    return f"Basic {token}"


async def test_exact_origin_sends_basic_auth_over_real_http(
    protocol_server: _ProtocolServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    port = protocol_server.server_address[1]
    _configure_profile(monkeypatch, f"http://127.0.0.1:{port}")
    result = await _request(f"http://127.0.0.1:{port}/ok")
    assert result["status"] == 200
    assert result["body_bytes"] == b"protocol-ok"
    assert protocol_server.requests == [("/ok", _basic_header())]


@pytest.mark.parametrize("mismatch", ["scheme", "host", "port"])
async def test_origin_mismatch_fails_before_real_dispatch(
    mismatch: str, protocol_server: _ProtocolServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    port = protocol_server.server_address[1]
    allowed = {
        "scheme": f"https://127.0.0.1:{port}",
        "host": f"http://localhost:{port}",
        "port": f"http://127.0.0.1:{port + 1}",
    }[mismatch]
    _configure_profile(monkeypatch, allowed)
    with pytest.raises(http_request.RequestError) as excinfo:
        await _request(f"http://127.0.0.1:{port}/ok")
    message = str(excinfo.value)
    assert "no credentials sent" in message
    assert "dummy-user" not in message
    assert "dummy-pass" not in message
    assert protocol_server.requests == []


@pytest.mark.parametrize(
    ("path", "second_auth_expected"),
    [("/redirect-same", True), ("/redirect-cross", False)],
)
async def test_redirect_auth_depends_on_real_origin(
    path: str,
    second_auth_expected: bool,
    protocol_server: _ProtocolServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    port = protocol_server.server_address[1]
    _configure_profile(monkeypatch, f"http://127.0.0.1:{port}")
    result = await _request(f"http://127.0.0.1:{port}{path}")
    assert result["status"] == 200
    assert result["body_bytes"] == b"protocol-ok"
    assert [request_path for request_path, _ in protocol_server.requests] == [
        path,
        "/final",
    ]
    assert protocol_server.requests[0][1] == _basic_header()
    if second_auth_expected:
        assert protocol_server.requests[1][1] == _basic_header()
    else:
        assert protocol_server.requests[1][1] is None


async def test_real_server_error_is_rejected_without_leaks(
    protocol_server: _ProtocolServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    port = protocol_server.server_address[1]
    _configure_profile(monkeypatch, f"http://127.0.0.1:{port}")
    with pytest.raises(http_request.RequestError) as excinfo:
        await _request(f"http://127.0.0.1:{port}/error?sig=dummy-secret")
    message = str(excinfo.value)
    assert "HTTP 500" in message
    assert "dummy-secret" not in message
    assert "dummy-user" not in message
    assert "dummy-pass" not in message
    assert protocol_server.requests == [("/error?sig=dummy-secret", _basic_header())]


async def test_unpatched_loopback_guard_rejects_target() -> None:
    with pytest.raises(http_request.RequestError, match="not a public"):
        await http_request.ensure_public_target("http://127.0.0.1/")


def test_checkout_matches_pinned_harness_revision() -> None:
    expected = os.environ.get("EXPECTED_REVISION")
    if expected is None:
        pytest.skip("EXPECTED_REVISION is supplied by the pinned protocol CI job")
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == expected
