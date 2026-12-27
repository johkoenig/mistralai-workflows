# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the connector URL checks in apps/worker/src/worker/workflows/util/pdf_ops.py (#88, #202).

http_get/http_put must refuse non-https URLs (urllib would read file://), hosts
outside FILE_CONNECTOR_URL_HOSTS (when set), and non-public targets (IP literals
like 169.254.169.254 or DNS names resolving to private/loopback addresses, #202);
redirect hops are re-validated by _ConnectorRedirectHandler. DNS is stubbed: no
test lookup leaves the process.
"""

import io
import urllib.request
from http.client import HTTPMessage
from pathlib import Path
from typing import cast

import pytest
from worker.workflows.util import pdf_ops
from worker.workflows.util.pdf_ops import check_connector_url, http_get, http_put

pytestmark = pytest.mark.unit

PUBLIC = ["93.184.216.34"]


@pytest.fixture(autouse=True)
def dns_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stubs DNS resolution to one public address (hermetic; no real lookup)."""
    monkeypatch.setattr(pdf_ops, "_resolve_host", lambda host, port: list(PUBLIC))


def test_check_connector_url_rejects_non_https() -> None:
    for url in (
        "file:///etc/hostname",
        "http://nextcloud.example/signed-download",
        "ftp://files.example/x",
    ):
        with pytest.raises(ValueError, match="https"):
            check_connector_url(url)


def test_check_connector_url_accepts_https() -> None:
    # check_connector_url validates and returns None; cast keeps mypy --strict
    # from rejecting the bind of a None-returning call (func-returns-value).
    result = cast(
        object, check_connector_url("https://nextcloud.example/download?sig=abc123")
    )
    assert result is None


def test_check_connector_url_enforces_host_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "FILE_CONNECTOR_URL_HOSTS", "nextcloud.example, Files.Example.com "
    )
    check_connector_url("https://nextcloud.example/download?x=1")
    check_connector_url("https://files.example.com/upload?x=1")  # case-insensitive
    with pytest.raises(ValueError, match="FILE_CONNECTOR_URL_HOSTS"):
        check_connector_url("https://evil.example/download?x=1")


def test_check_connector_url_rejects_non_public_ip_literals() -> None:
    for url in (
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.1/internal",
        "https://127.0.0.1/",
        "https://[::1]/",
    ):
        with pytest.raises(ValueError, match="not a public"):
            check_connector_url(url)


def test_check_connector_url_rejects_non_public_dns_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        pdf_ops, "_resolve_host", lambda host, port: ["192.168.1.10", "93.184.216.34"]
    )
    with pytest.raises(ValueError, match="non-public"):
        check_connector_url("https://rebind.example/secret")


def test_check_connector_url_rejects_unresolvable_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdf_ops, "_resolve_host", lambda host, port: [])
    with pytest.raises(ValueError, match="does not resolve"):
        check_connector_url("https://gone.example/x")


def test_redirect_handler_revalidates_hops() -> None:
    opener = pdf_ops._connector_opener()
    handlers: list[urllib.request.BaseHandler] = getattr(opener, "handlers", [])
    handler = next(
        h for h in handlers if isinstance(h, urllib.request.HTTPRedirectHandler)
    )
    req = urllib.request.Request("https://example.com/")
    fp = io.BytesIO(b"")
    headers = HTTPMessage()
    with pytest.raises(ValueError, match="https"):
        handler.redirect_request(
            req, fp, 302, "Found", headers, "http://169.254.169.254/x"
        )
    with pytest.raises(ValueError, match="not a public"):
        handler.redirect_request(
            req, fp, 302, "Found", headers, "https://169.254.169.254/latest"
        )


def test_http_get_rejects_file_url_before_fetching(tmp_path: Path) -> None:
    dest = tmp_path / "out.bin"
    with pytest.raises(ValueError, match="https"):
        http_get("file:///etc/hostname", str(dest))
    assert not dest.exists()


def test_http_get_rejects_non_public_target_before_fetching(tmp_path: Path) -> None:
    dest = tmp_path / "out.bin"
    with pytest.raises(ValueError, match="not a public"):
        http_get("https://169.254.169.254/latest/meta-data", str(dest))
    assert not dest.exists()


def test_http_put_rejects_non_https(tmp_path: Path) -> None:
    src = tmp_path / "in.bin"
    src.write_bytes(b"data")
    with pytest.raises(ValueError, match="https"):
        http_put("http://nextcloud.example/upload?sig=x", str(src))
