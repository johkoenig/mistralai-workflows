"""Tests for the connector URL allowlist in apps/worker/src/worker/workflows/util/pdf_ops.py (issue #88).

http_get/http_put must refuse non-https URLs (urllib would read file://) and,
when FILE_CONNECTOR_URL_HOSTS is set, hosts outside the allowlist.
"""

import pytest
from worker.workflows.util.pdf_ops import check_connector_url, http_get, http_put

pytestmark = pytest.mark.unit


def test_check_connector_url_rejects_non_https():
    for url in (
        "file:///etc/hostname",
        "http://nextcloud.example/signed-download",
        "ftp://files.example/x",
    ):
        with pytest.raises(ValueError, match="https"):
            check_connector_url(url)


def test_check_connector_url_accepts_https():
    check_connector_url("https://nextcloud.example/download?sig=abc123")


def test_check_connector_url_enforces_host_allowlist(monkeypatch):
    monkeypatch.setenv(
        "FILE_CONNECTOR_URL_HOSTS", "nextcloud.example, Files.Example.com "
    )
    check_connector_url("https://nextcloud.example/download?x=1")
    check_connector_url("https://files.example.com/upload?x=1")  # case-insensitive
    with pytest.raises(ValueError, match="FILE_CONNECTOR_URL_HOSTS"):
        check_connector_url("https://evil.example/download?x=1")


def test_http_get_rejects_file_url_before_fetching(tmp_path):
    dest = tmp_path / "out.bin"
    with pytest.raises(ValueError, match="https"):
        http_get("file:///etc/hostname", str(dest))
    assert not dest.exists()


def test_http_put_rejects_non_https(tmp_path):
    src = tmp_path / "in.bin"
    src.write_bytes(b"data")
    with pytest.raises(ValueError, match="https"):
        http_put("http://nextcloud.example/upload?sig=x", str(src))
