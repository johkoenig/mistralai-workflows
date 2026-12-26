# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Stateless server-side HTTP request (http-request): executes one request and returns or stores the body.

The design of `http-request` is the **Stateless Request**: every run is complete in
itself, carries no state between runs, and ends with nothing held. A possible future
**Stateful** variant (`http-request-stateful`) would keep a session (login cookie)
alive across a bounded sequence of requests on the same origin; that variant is
deliberately not part of this workflow - authentication is a per-request profile lookup
with no session state (no login POST, no session cache; see the Authentication section).

The workflow runs server-side on the deployment host, where general outbound network
access exists. Per run it performs exactly one request - no bulk requests, no automated
retry loop.

**Protocol scope**: the start input requires an absolute http/https URL - this is a
deliberate boundary, no other scheme (`ftp`, `file`, `smb`, ...) is ever accepted.
If a non-HTTP transport is needed, it gets its own workflow with its own threat model.

Request parameters are configurable: method, headers, a text body (`body`) or a
binary-safe base64 body (`body_base64`), timeout, maximum request/response size and a
bounded redirect count. The configurable method and bodies also cover plain REST calls,
so no separate `rest-*` area is needed. `body_base64` is decoded to raw bytes before
sending, so PUT/POST of arbitrary binary (PDFs, images, Office files) is byte-identical
end to end; the plain text `body` is sent as UTF-8 and is only safe for payloads that
are already valid UTF-8. The response body is returned **exactly as delivered by the
server**, without transformation (for ordinary web pages the complete HTML document);
post-processing (text/link extraction) is not part of this workflow.

**WebDAV (RFC 4918, issue #192)**: the method set additionally accepts PROPFIND,
PROPPATCH, MKCOL, COPY, MOVE, LOCK and UNLOCK, so the workflow can operate against
WebDAV endpoints such as a Nextcloud public share served at `public.php/webdav/`.
Request bodies (XML) go through `body`/`body_base64` as usual; WebDAV headers (Depth,
Destination, Overwrite, If, Timeout) are passed through unchanged like any other
header; LOCK/UNLOCK go through without lock-token management (the caller constructs `If`
headers and tracks tokens). Responses - including a 207 Multi-Status XML - are
returned raw, never parsed or converted to a structured listing; parsing stays with
the caller. COPY and MOVE carry a server-side `Destination` absolute URL, which is
validated by the same public-egress rules as the request URL (including
HTTP_REQUEST_ALLOWED_HOSTS) and fails cleanly before any request is sent when the
destination is not public or not allowlisted.

**Egress guard (SSRF protection)**: the worker host has general outbound access, so the
target URL is restricted to public, globally routable addresses - IP literals are
rejected directly, DNS names are resolved per request and rejected when any resolved
address is not public (loopback, RFC1918, link-local incl. cloud metadata
169.254.0.0/16, multicast, reserved). Every redirect hop is re-validated the same way.
An optional host allowlist (`HTTP_REQUEST_ALLOWED_HOSTS`, comma-, semicolon- or
whitespace-separated) narrows the egress further.

Two output modes:

- inline (default): the body comes back in the run result - UTF-8 text as `body` with
  `body_encoding: "utf-8"`, anything else base64 with `body_encoding: "base64"` (capped
  at HTTP_MAX_INLINE_BYTES; larger bodies belong in file mode);
- write-to-file (`output_path`): the body is streamed to a Nextcloud file path (text
  and binary), capped at `max_response_bytes`, never overwriting (collision suffix
  `_2`, `_3`, ...), and nothing is written when the retrieval fails.

Client identity: the workflow runs as a regular HTTP client with the standard
identification headers (`Accept`, `Accept-Language`, `User-Agent`). No curated list of
browser strings exists in this repository: the identity is either given explicitly per
request (`user_agent`, or a `User-Agent` entry in `headers`) or not changed at all - then
the underlying HTTP library identifies itself honestly (httpx sends its own
`python-httpx/<version>` identifier). An explicitly configured identity is consistent
per request, never randomized.

Authentication (profile-based, origin-bound): the start input carries `url` plus an
optional `profile`; empty `profile` is an anonymous request. Credentials
never live in workflow parameters, logs, results or the repository: they are read from
per-profile environment variables on the deployment host (declared by name in
`.env.example`, real values only on the host):

- `HTTP__<PROFILE>__SCHEME`: `basic` in the first iteration (HTTP Basic, RFC 7617)
- `HTTP__<PROFILE>__USERNAME`
- `HTTP__<PROFILE>__PASSWORD`
- `HTTP__<PROFILE>__ALLOWED_ORIGINS`: comma-separated absolute HTTP(S) origins this
  profile may be used with; scheme, host and effective port must all match
- `HTTP__<PROFILE>__ALLOWED_HOSTS`: legacy hostnames, mapped to HTTPS port 443

One of `ALLOWED_ORIGINS` or `ALLOWED_HOSTS` is mandatory and fail-closed. If the
parsed request origin does not match, the run fails cleanly before any request is
sent. Profiles are validated at startup (incomplete ones are logged with their reason
and refused at call time, mirroring the email area); the workflow itself stays
registered without any profile (anonymous works). Authentication failures surface as
credential-free errors that name only the normalized origin, never credentials.

connector: name of the file connector from FILE_CONNECTORS_NEXTCLOUD_MCP (empty = default); only
used in write-to-file mode.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import tempfile
from collections.abc import Callable
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pydantic
from mistralai import workflows
from mistralai.workflows.plugins.mistralai.connectors import uses_connectors

if TYPE_CHECKING:
    import httpx
    from httpcore import AsyncNetworkBackend, AsyncNetworkStream

from worker.workflows.http.profiles import (
    HttpAuthProfile,
    format_origin,
    load_http_profiles,
    url_origin,
)

# The env package does filesystem work at import time (root .env discovery), which the
# workflow sandbox forbids; it is first-party and side-effect-safe for workflow code,
# so its list parser is imported as a passthrough module.
with workflows.workflow.unsafe.imports_passed_through():
    from env.lists import parse_env_list

from worker.workflows.util.ocr import run_with_heartbeat
from worker.workflows.util.pdf_ops import (
    DEFAULT_FILE_CONNECTOR,
    FILE_CONNECTORS_NEXTCLOUD_MCP,
    file_client,
    file_connectors,
    http_put,
    list_names,
    nc_call,
    pick_url,
    unique_filename,
)

logger = logging.getLogger("worker.http_request")

# RFC 4918 WebDAV methods the workflow accepts (issue #192); COPY/MOVE carry a
# server-side Destination URL that is egress-validated like the request URL
WEBDAV_METHODS = frozenset(
    {"PROPFIND", "PROPPATCH", "MKCOL", "COPY", "MOVE", "LOCK", "UNLOCK"}
)
# HTTP methods the workflow accepts: the REST set plus the WebDAV set (no CONNECT,
# no TRACE); the configurable method covers plain REST and WebDAV calls alike
ALLOWED_METHODS = frozenset(
    {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"} | WEBDAV_METHODS
)
# default per-request timeout in seconds (env knob HTTP_TIMEOUT_S)
HTTP_TIMEOUT_S = int(os.environ.get("HTTP_TIMEOUT_S", "60"))
# hard cap for the per-request timeout, so a start input cannot disable it (env knob)
HTTP_TIMEOUT_MAX_S = int(os.environ.get("HTTP_TIMEOUT_MAX_S", "300"))
# default maximum response size in bytes (env knob; 50 MiB bounds worker memory/disk)
HTTP_MAX_RESPONSE_BYTES = int(
    os.environ.get("HTTP_MAX_RESPONSE_BYTES", str(50 * 1024 * 1024))
)
# hard cap for max_response_bytes, mirroring MAX_DOWNLOAD_BYTES (env knob)
HTTP_MAX_RESPONSE_BYTES_CAP = int(
    os.environ.get("HTTP_MAX_RESPONSE_BYTES_CAP", str(500 * 1024 * 1024))
)
# default maximum decoded request-body size in bytes (env knob; bounds what a start
# input can push towards the target in one request)
HTTP_MAX_REQUEST_BYTES = int(
    os.environ.get("HTTP_MAX_REQUEST_BYTES", str(50 * 1024 * 1024))
)
# hard cap for max_request_bytes, so a start input cannot disable the request-size cap
HTTP_MAX_REQUEST_BYTES_CAP = int(
    os.environ.get("HTTP_MAX_REQUEST_BYTES_CAP", str(500 * 1024 * 1024))
)
# cap for bodies returned inline in the run result (env knob); larger bodies use file mode
HTTP_MAX_INLINE_BYTES = int(
    os.environ.get("HTTP_MAX_INLINE_BYTES", str(5 * 1024 * 1024))
)
# default bound on followed redirects (env knob); hard cap 10 so redirects stay bounded
HTTP_MAX_REDIRECTS = int(os.environ.get("HTTP_MAX_REDIRECTS", "5"))
HTTP_MAX_REDIRECTS_CAP = 10
# optional egress allowlist (env knob): list-separated host names (comma, semicolon
# or whitespace) the workflow may contact at all; empty (default) allows every
# public, globally routable host
HTTP_REQUEST_ALLOWED_HOSTS = frozenset(
    host.lower()
    for host in parse_env_list(os.environ.get("HTTP_REQUEST_ALLOWED_HOSTS", ""))
)
# standard client identification headers sent unless overridden per request
DEFAULT_ACCEPT = "*/*"
DEFAULT_ACCEPT_LANGUAGE = "en-US,en;q=0.9"
# read chunk size while streaming a response body (bounds memory per read)
STREAM_CHUNK_BYTES = 1024 * 1024


class RequestError(Exception):
    """Retrieval failure with a credential-free message (surfaces as action "error")."""


class HttpRequestInput(pydantic.BaseModel):
    """Start input of the http-request workflow.

    Attributes:
        url (str): Absolute http/https URL of the single request per run; no other
            scheme is accepted (protocol scope: HTTP(S) only, ever).
        method (str): HTTP method (default GET; ALLOWED_METHODS covers REST and the
            RFC 4918 WebDAV methods PROPFIND, PROPPATCH, MKCOL, COPY, MOVE, LOCK,
            UNLOCK).
        headers (dict[str, str]): Additional request headers; entries override the
            standard identification headers (Accept, Accept-Language, User-Agent).
        body (str): Optional request body (text, sent as UTF-8); only safe for
            payloads that are already valid UTF-8. Mutually exclusive with
            body_base64.
        body_base64 (str): Optional request body as base64; decoded to raw bytes and
            sent binary-safe (exactly one of body / body_base64 may be set).
        user_agent (str): Explicit client identity. Empty (default) leaves the
            User-Agent unset, so the underlying HTTP library identifies itself
            honestly; no browser-string list is maintained in the repository.
        timeout_s (int): Per-request timeout in seconds (clamped to
            HTTP_TIMEOUT_MAX_S).
        max_request_bytes (int): Maximum decoded request-body size in bytes
            (clamped to HTTP_MAX_REQUEST_BYTES_CAP); a larger body is an error before
            any request is sent, never truncated silently.
        max_response_bytes (int): Maximum response body size in bytes (clamped to
            HTTP_MAX_RESPONSE_BYTES_CAP); larger responses are an error, never
            truncated silently.
        max_redirects (int): Bound on followed redirects (clamped to
            HTTP_MAX_REDIRECTS_CAP).
        profile (str): Secret profile name (server-side configured via
            HTTP__<PROFILE>__*). Empty: anonymous request, unchanged behavior. The
            parsed URL origin must match the profile's ALLOWED_ORIGINS (or legacy
            ALLOWED_HOSTS mapped to HTTPS port 443), otherwise the run fails before
            any request is sent.
        output_path (str): Nextcloud file path for write-to-file mode (text and
            binary); empty (default) returns the body inline in the result.
        apply_changes (bool): False = dry run: the request is validated and
            performed, but nothing is written to output_path (plan/report only).
        connector (str): File connector name for write-to-file mode (empty = default).
    """

    url: str
    method: str = "GET"
    headers: dict[str, str] = pydantic.Field(default_factory=dict)
    body: str = ""
    body_base64: str = ""
    user_agent: str = ""
    timeout_s: int = HTTP_TIMEOUT_S
    max_request_bytes: int = HTTP_MAX_REQUEST_BYTES
    max_response_bytes: int = HTTP_MAX_RESPONSE_BYTES
    max_redirects: int = HTTP_MAX_REDIRECTS
    profile: str = ""
    output_path: str = ""
    apply_changes: bool = True
    connector: str = ""


def _is_public_ip_literal(host: str) -> bool | None:
    """Whether a host string is an IP literal, and whether that literal is public.

    Args:
        host (str): The URL hostname (lowercased, brackets stripped by urlsplit).

    Returns:
        bool | None: None when host is a DNS name (not an IP literal), otherwise True
        when the literal is globally routable, False for
        loopback/private/link-local/etc.
    """
    import ipaddress

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    return ip.is_global


def _safe_url(url: str) -> str:
    """The URL without query string, fragment and userinfo, for logs, results and errors.

    Signed URLs carry their token in the query string and callers may embed
    credentials as userinfo; the documented rule is that neither ever appears in
    logs, results or error messages, so every URL that leaves the module goes
    through this helper.

    Args:
        url (str): The full request URL.

    Returns:
        str: scheme://host[:port]/path — query, fragment and userinfo stripped.
    """
    import urllib.parse

    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if ":" in host:  # IPv6 literal: hostname strips the brackets
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        port = None
    netloc = f"{host}:{port}" if port is not None else host
    return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, "", ""))


def validate_url(url: str) -> str | None:
    """Checks that a URL is absolute with an http/https scheme and a public target.

    IP literals are checked directly (pure, no DNS); DNS names are resolved and
    checked per request inside the activity (see ensure_public_target), also on
    every redirect hop. URLs carrying userinfo are rejected: credentials come
    from server-side profiles only, never from workflow parameters.

    Args:
        url (str): The URL from the start input.

    Returns:
        str | None: None when valid, otherwise a human-readable error message.
    """
    import urllib.parse

    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return f"url must be absolute with scheme http or https: {_safe_url(url)!r}"
    if parts.username is not None or parts.password is not None:
        return "url must not contain userinfo; credentials come from server-side profiles only"
    try:
        _ = parts.port
    except ValueError:
        return "url must have a valid port"
    host = parts.hostname or ""
    if _is_public_ip_literal(host) is False:
        return f"url host {host!r} is not a public, globally routable address"
    return None


def _resolve_host(host: str, port: int) -> list[str]:
    """Resolves a host name to its IP addresses (blocking; called via to_thread).

    Raises OSError when the name does not resolve (from ``socket.getaddrinfo``).

    Args:
        host (str): The DNS name to resolve.
        port (int): The port (part of the getaddrinfo service argument).

    Returns:
        list[str]: The list of resolved IP address strings.
    """
    import socket

    return sorted(
        {
            str(info[4][0])
            for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        }
    )


async def ensure_public_target(
    url: str, resolver: Callable[[str, int], list[str]] | None = None
) -> None:
    """Rejects a request URL whose target may not be contacted from the worker host.

    Runs inside activities only (DNS resolution is I/O). A URL is rejected when its
    scheme is not http/https, when its host is not in HTTP_REQUEST_ALLOWED_HOSTS (when
    that allowlist is set), or when it is or resolves to a non-public address
    (loopback, private, link-local incl. cloud metadata 169.254.0.0/16, multicast,
    reserved, unspecified) - so internal services are unreachable even via a
    redirect hop.

    Args:
        url (str): The absolute request URL (initial or redirect target).
        resolver (Callable[[str, int], list[str]] | None): Host -> addresses function
            (injectable for tests); defaults to DNS via :func:`_resolve_host`.

    Raises:
        RequestError: When the target is not allowed; the message names the host and
            the reason, never any credential.
    """
    import ipaddress
    import urllib.parse

    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise RequestError(
            f"url must be absolute with scheme http or https: {_safe_url(url)!r}"
        )
    host = parts.hostname.lower()
    if HTTP_REQUEST_ALLOWED_HOSTS and host not in HTTP_REQUEST_ALLOWED_HOSTS:
        raise RequestError(f"host {host!r} is not in HTTP_REQUEST_ALLOWED_HOSTS")
    try:
        port = parts.port
    except ValueError as exc:
        raise RequestError("url must have a valid port") from exc
    literal = _is_public_ip_literal(host)
    if literal is False:
        raise RequestError(f"host {host!r} is not a public, globally routable address")
    if literal is None:
        port = port or (443 if parts.scheme == "https" else 80)
        resolve = resolver or _resolve_host
        try:
            addresses = await asyncio.to_thread(resolve, host, port)
        except OSError as exc:
            raise RequestError(
                f"host {host!r} does not resolve: {exc.__class__.__name__}"
            ) from exc
        if not addresses:
            raise RequestError(f"host {host!r} does not resolve")
        for address in addresses:
            if not ipaddress.ip_address(address).is_global:
                raise RequestError(
                    f"host {host!r} resolves to a non-public address; request blocked"
                )


def _public_ip_network_backend() -> AsyncNetworkBackend:
    """Builds the network backend that pins connections to validated public IPs (#203).

    ensure_public_target validates the DNS answers of a URL, but httpx resolves again
    independently when connecting - a rebinding DNS name could pass the check with a
    public address and connect to a private one. The backend returned here performs a
    single getaddrinfo in connect_tcp, rejects non-public answers and connects to a
    validated address, so validation and connection share one resolution (TLS
    SNI/cert verification still use the original hostname).

    Returns:
        AsyncNetworkBackend: An httpcore AnyIOBackend subclass instance with the
        pinning connect_tcp.
    """
    import httpcore
    from httpcore._backends.anyio import AnyIOBackend

    class _PublicIPNetworkBackend(AnyIOBackend):
        """Network backend that resolves, validates and connects in one step (#203)."""

        async def connect_tcp(
            self,
            host: str,
            port: int,
            timeout: float | None = None,
            local_address: str | None = None,
            socket_options: Any = None,
        ) -> AsyncNetworkStream:
            """Resolves host once, rejects non-public answers, connects to a validated IP.

            Args:
                host (str): The origin hostname (or an IP literal) to connect to.
                port (int): The origin port.
                timeout (float | None): Connect timeout in seconds.
                local_address (str | None): Optional local bind address.
                socket_options (Any): Optional socket options.

            Returns:
                AsyncNetworkStream: The connected network stream.

            Raises:
                httpcore.ConnectError: When the host is or resolves to a non-public
                    address, or does not resolve.
            """
            import ipaddress

            literal = _is_public_ip_literal(host)
            if literal is True:
                pass  # public IP literal: connect directly
            elif literal is False:
                raise httpcore.ConnectError(
                    f"host {host!r} is not a public, globally routable address"
                )
            else:
                addresses = await asyncio.to_thread(_resolve_host, host, port)
                if not addresses:
                    raise httpcore.ConnectError(f"host {host!r} does not resolve")
                for address in addresses:
                    if not ipaddress.ip_address(address).is_global:
                        raise httpcore.ConnectError(
                            f"host {host!r} resolves to a non-public address; "
                            "connection blocked"
                        )
                host = addresses[0]
            return await super().connect_tcp(
                host,
                port,
                timeout=timeout,
                local_address=local_address,
                socket_options=socket_options,
            )

    return _PublicIPNetworkBackend()


def _pinned_transport() -> httpx.AsyncHTTPTransport:
    """Builds an httpx transport whose connection pool uses the pinning backend (#203).

    Returns:
        httpx.AsyncHTTPTransport: An httpx.AsyncHTTPTransport with the pinning
        network backend in its pool.
    """
    import httpcore
    import httpx

    class _PinnedAsyncTransport(httpx.AsyncHTTPTransport):
        """httpx transport whose connection pool uses the pinning network backend."""

        def __init__(self) -> None:
            """Builds the default transport, then swaps in the pinned pool."""
            super().__init__()
            self._pool = httpcore.AsyncConnectionPool(
                network_backend=_public_ip_network_backend()
            )

    return _PinnedAsyncTransport()


def check_method(method: str) -> tuple[str, str | None]:
    """Checks the request method against ALLOWED_METHODS.

    Args:
        method (str): The method from the start input (any case).

    Returns:
        tuple[str, str | None]: The uppercase method and None when valid, otherwise
        the normalized method and a human-readable error message.
    """
    normalized = method.strip().upper()
    if normalized not in ALLOWED_METHODS:
        return normalized, (
            f"unsupported method {method!r}; allowed: {sorted(ALLOWED_METHODS)}"
        )
    return normalized, None


def clamp_limits(
    timeout_s: int,
    max_request_bytes: int,
    max_response_bytes: int,
    max_redirects: int,
) -> tuple[int, int, int, int]:
    """Clamps the request limits to their hard caps.

    Args:
        timeout_s (int): Requested per-request timeout in seconds.
        max_request_bytes (int): Requested maximum decoded request-body size in
            bytes.
        max_response_bytes (int): Requested maximum response size in bytes.
        max_redirects (int): Requested redirect bound.

    Returns:
        tuple[int, int, int, int]: Tuple (timeout_s, max_request_bytes,
        max_response_bytes, max_redirects) clamped into [1, HTTP_TIMEOUT_MAX_S],
        [1, HTTP_MAX_REQUEST_BYTES_CAP], [1, HTTP_MAX_RESPONSE_BYTES_CAP] and
        [0, HTTP_MAX_REDIRECTS_CAP].
    """
    timeout = max(1, min(timeout_s, HTTP_TIMEOUT_MAX_S))
    request_size = max(1, min(max_request_bytes, HTTP_MAX_REQUEST_BYTES_CAP))
    size = max(1, min(max_response_bytes, HTTP_MAX_RESPONSE_BYTES_CAP))
    redirects = max(0, min(max_redirects, HTTP_MAX_REDIRECTS_CAP))
    return timeout, request_size, size, redirects


def resolve_request_body(
    body: str, body_base64: str, max_decoded_bytes: int | None = None
) -> tuple[bytes | None, str | None]:
    """Validates the body inputs and returns the raw request body bytes.

    Exactly one of `body` (UTF-8 text) and `body_base64` (base64 of the raw bytes) may
    be set; the base64 is decoded strictly, so invalid input is rejected here, before
    any request is sent. When max_decoded_bytes is given, the size cap is enforced on
    the **encoded** length before decoding (base64 decodes to at most 3/4 of the
    encoded length), so an over-cap payload is rejected without allocating the
    decoded bytes.

    Args:
        body (str): Optional plain-text request body.
        body_base64 (str): Optional base64-encoded request body.
        max_decoded_bytes (int | None): Optional cap on the decoded body size in
            bytes.

    Returns:
        tuple[bytes | None, str | None]: Tuple (body bytes or None when no body,
        error): the encoded/decoded body and None when valid, otherwise None and a
        human-readable error message.
    """
    if body and body_base64:
        return None, "body and body_base64 are mutually exclusive; set exactly one"
    if body_base64:
        if (
            max_decoded_bytes is not None
            and len(body_base64) // 4 * 3 - 2
            > max_decoded_bytes  # minus up to 2 padding bytes
        ):
            return (
                None,
                f"body_base64 exceeds the decoded-size cap max_request_bytes={max_decoded_bytes}",
            )
        try:
            return base64.b64decode(body_base64, validate=True), None
        except (ValueError, TypeError):
            return None, "body_base64 is not valid base64"
    if body and max_decoded_bytes is not None and len(body) > max_decoded_bytes:
        return (
            None,
            f"body exceeds the size cap max_request_bytes={max_decoded_bytes}",
        )
    return body.encode("utf-8") if body else None, None


def build_request_headers(extra: dict[str, str], user_agent: str) -> dict[str, str]:
    """Builds the request headers: standard identification plus per-request overrides.

    Without an explicit identity (empty user_agent and no User-Agent in extra) no
    User-Agent header is set at all, so the HTTP library identifies itself honestly.

    Args:
        extra (dict[str, str]): Per-request headers from the start input; they
            override the defaults.
        user_agent (str): Explicit client identity (empty = library default).

    Returns:
        dict[str, str]: The header dict to send.
    """
    headers: dict[str, str] = {
        "Accept": DEFAULT_ACCEPT,
        "Accept-Language": DEFAULT_ACCEPT_LANGUAGE,
    }
    headers.update(extra)
    if user_agent:
        headers["User-Agent"] = user_agent
    return headers


def resolve_profile(profile: str, url: str) -> HttpAuthProfile:
    """Resolves one auth profile for a request URL, fail-closed (runs inside activities).

    Reads the ``HTTP__<PROFILE>__*`` environment variables of the deployment host.
    A profile disabled at startup (incomplete configuration) is refused here at call
    time, and a request origin outside the profile's allowed origins fails before
    any request is sent - credentials are never sent to an unrelated origin.

    Args:
        profile (str): The profile name from the start input.
        url (str): The absolute request URL.

    Returns:
        HttpAuthProfile: The validated profile.

    Raises:
        RequestError: On an unknown or disabled profile, an invalid port, or an
            origin mismatch; the message never contains any credential value.
    """
    profiles, disabled = load_http_profiles()
    if profile in disabled:
        raise RequestError(f"auth profile {profile!r} is disabled: {disabled[profile]}")
    if profile not in profiles:
        raise RequestError(
            f"unknown auth profile {profile!r}; configured profiles: {sorted(profiles)}"
        )
    resolved = profiles[profile]
    try:
        origin = url_origin(url)
    except ValueError as exc:
        raise RequestError(
            "request URL has an invalid port; no credentials sent"
        ) from exc
    if origin not in resolved.allowed_origins:
        allowed = sorted(format_origin(item) for item in resolved.allowed_origins)
        raise RequestError(
            f"auth profile {profile!r} is not allowed for origin "
            f"{format_origin(origin)!r} (ALLOWED_ORIGINS: {allowed}); "
            "request refused, no credentials sent"
        )
    return resolved


def _write_file(path: str, data: bytes) -> None:
    """Writes bytes to a local file (sync helper, called from activities only).

    Args:
        path (str): Local destination path.
        data (bytes): The exact bytes to write.
    """
    with open(path, "wb") as handle:
        handle.write(data)


def encode_body(body: bytes) -> dict[str, str]:
    """Encodes a response body for the inline result without transforming it.

    Args:
        body (bytes): Raw response body bytes exactly as delivered by the server.

    Returns:
        dict[str, str]: Dict with `body` and `body_encoding`: UTF-8 text when the
        body decodes strictly as UTF-8, otherwise the base64 of the raw bytes.
    """
    try:
        return {"body": body.decode("utf-8"), "body_encoding": "utf-8"}
    except UnicodeDecodeError:
        return {
            "body": base64.b64encode(body).decode("ascii"),
            "body_encoding": "base64",
        }


async def _stream_response(
    client: Any,
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    auth: Any,
    max_response_bytes: int,
    max_redirects: int,
) -> dict[str, Any]:
    """Performs the single request (following bounded, re-validated redirects).

    Redirects are followed manually, one hop at a time: every hop's URL passes
    ensure_public_target again, so a redirect cannot lead to an internal target.
    On the first hop to a **different origin** (scheme + host + port), credential
    material is stripped - an Authorization header, a Cookie header and basic auth
    are not forwarded to the redirect target; the request continues anonymously
    from there on.

    Args:
        client (Any): The httpx.AsyncClient (timeout already set; redirects NOT
            followed by the client, this loop handles them).
        method (str): Normalized HTTP method.
        url (str): Absolute request URL.
        headers (dict[str, str]): Request headers (never logged, may carry the
            session cookie).
        body (bytes | None): Optional raw request body bytes (already decoded; sent
            as-is, binary-safe).
        auth (Any): httpx auth object for basic authentication, or None.
        max_response_bytes (int): Hard cap on the response body size.
        max_redirects (int): Bound on followed redirects (already clamped).

    Returns:
        dict[str, Any]: Dict with status, final_url, content_type, size and
        body_bytes.

    Raises:
        RequestError: On over-limit responses, HTTP status >= 400, too many redirects
            or a redirect/initial target outside the public egress (credential-free).
    """
    import urllib.parse

    current_url = url
    current_method = method
    current_body = body
    current_headers = dict(headers)
    current_auth = auth
    redirects_left = max_redirects
    while True:
        await ensure_public_target(current_url)
        content = current_body or None
        async with client.stream(
            current_method,
            current_url,
            headers=current_headers,
            content=content,
            auth=current_auth,
            follow_redirects=False,
        ) as response:
            status = response.status_code
            location = response.headers.get("location")
            if response.is_redirect and location:
                if redirects_left <= 0:
                    raise RequestError(
                        f"more than max_redirects={max_redirects} redirects"
                    )
                redirects_left -= 1
                next_url = urllib.parse.urljoin(current_url, location)
                try:
                    cross_origin = url_origin(next_url) != url_origin(current_url)
                except ValueError as exc:
                    raise RequestError("redirect target has an invalid port") from exc
                if cross_origin:
                    current_headers = {
                        key: value
                        for key, value in current_headers.items()
                        if key.lower() not in ("cookie", "authorization")
                    }
                    current_auth = None
                current_url = next_url
                if status == 303 or (status in (301, 302) and current_method == "POST"):
                    current_method = "GET"
                    current_body = None
                continue
            content_type = response.headers.get("content-type", "")
            final_url = _safe_url(str(response.url))
            collected = bytearray()
            async for chunk in response.aiter_bytes(STREAM_CHUNK_BYTES):
                collected += chunk
                if len(collected) > max_response_bytes:
                    raise RequestError(
                        f"response exceeds max_response_bytes={max_response_bytes}"
                    )
            if status >= 400:
                raise RequestError(
                    f"HTTP {status} for {current_method} {_safe_url(current_url)}"
                )
            return {
                "status": status,
                "final_url": final_url,
                "content_type": content_type,
                "size": len(collected),
                "body_bytes": bytes(collected),
            }


async def _request_core(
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
) -> dict[str, Any]:
    """Resolves authentication and performs the one request (runs inside activities).

    All I/O and all secret handling happen here, inside the activity: the workflow
    itself only ever passes the auth profile name, so no secret crosses the workflow
    boundary into the execution history. The body inputs stay JSON-safe strings across
    the activity boundary (raw bytes are not JSON-serializable); they are validated and
    decoded here, before any request is sent.

    Args:
        url (str): Absolute request URL.
        method (str): Normalized HTTP method.
        headers (dict[str, str]): Per-request header overrides.
        body (str): Optional plain-text request body (mutually exclusive with
            body_base64).
        body_base64 (str): Optional base64-encoded request body (decoded here,
            binary-safe).
        user_agent (str): Explicit client identity (empty = library default).
        timeout_s (int): Per-request timeout in seconds (already clamped).
        max_request_bytes (int): Decoded request-body cap in bytes (already
            clamped).
        max_response_bytes (int): Response size cap (already clamped).
        max_redirects (int): Redirect bound (already clamped).
        profile (str): Auth profile name (empty = anonymous request).

    Returns:
        dict[str, Any]: The response metadata plus the body (see _stream_response).

    Raises:
        RequestError: On invalid body inputs (before any request), configuration,
            authentication or request failures.
    """
    import httpx

    body_bytes, body_error = resolve_request_body(body, body_base64, max_request_bytes)
    if body_error:
        raise RequestError(body_error)
    request_headers = build_request_headers(headers, user_agent)
    if method in ("COPY", "MOVE"):
        # RFC 4918: the Destination header is a server-side absolute URL; it gets
        # the same public-egress validation as the request URL, so a COPY/MOVE can
        # never push data to an internal target - checked before any request is sent
        destination = next(
            (
                value
                for key, value in request_headers.items()
                if key.lower() == "destination"
            ),
            "",
        )
        if not destination:
            raise RequestError(f"{method} requires a Destination header (absolute URL)")
        await ensure_public_target(destination)
    auth: Any = None
    if profile:
        resolved = resolve_profile(profile, url)
        if resolved.scheme == "basic":
            auth = httpx.BasicAuth(resolved.username, resolved.password)
    timeout = httpx.Timeout(timeout_s)
    async with httpx.AsyncClient(
        transport=_pinned_transport(), timeout=timeout, follow_redirects=False
    ) as client:
        return await _stream_response(
            client,
            method,
            url,
            request_headers,
            body_bytes,
            auth,
            max_response_bytes,
            max_redirects,
        )


@workflows.activity(
    name="http-request-inline",
    start_to_close_timeout=timedelta(minutes=10),
    retry_policy_max_attempts=1,
)
async def request_inline(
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
    """Executes the request and returns metadata plus the body for the inline result.

    The body inputs are JSON-safe strings across the activity boundary and are
    validated/decoded inside _request_core, before any request is sent.

    Args:
        url (str): Absolute request URL.
        method (str): Normalized HTTP method.
        headers (dict[str, str]): Per-request header overrides.
        body (str): Optional plain-text request body (mutually exclusive with
            body_base64).
        body_base64 (str): Optional base64-encoded request body (decoded inside,
            binary-safe).
        user_agent (str): Explicit client identity (empty = library default).
        timeout_s (int): Per-request timeout in seconds.
        max_request_bytes (int): Decoded request-body cap in bytes.
        max_response_bytes (int): Response size cap in bytes.
        max_redirects (int): Redirect bound.
        profile (str): Auth profile name (empty = anonymous request).
        apply_changes (bool): False = dry run (action "planned"; the request still
            runs, nothing is written anywhere).

    Returns:
        dict[str, Any]: Dict with action "fetched" (or "planned" on a dry run),
        status, final_url, content_type, size and the encoded body (see encode_body).

    Raises:
        RequestError: On any failure, or when the body exceeds HTTP_MAX_INLINE_BYTES
            (then write-to-file mode is the right output mode).
    """
    logger.info("request inline %s %s", method, _safe_url(url))
    result = await _request_core(
        url,
        method,
        headers,
        body,
        body_base64,
        user_agent,
        timeout_s,
        max_request_bytes,
        max_response_bytes,
        max_redirects,
        profile,
    )
    body_bytes = result.pop("body_bytes")
    if len(body_bytes) > HTTP_MAX_INLINE_BYTES:
        raise RequestError(
            f"response body is {len(body_bytes)} bytes, above the inline limit "
            f"HTTP_MAX_INLINE_BYTES={HTTP_MAX_INLINE_BYTES}; "
            "use output_path (write-to-file mode) for larger bodies"
        )
    encoded = encode_body(body_bytes)
    return {
        "action": "fetched" if apply_changes else "planned",
        "url": _safe_url(url),
        "status": result["status"],
        "final_url": result["final_url"],
        "content_type": result["content_type"],
        "size": result["size"],
        "body": encoded["body"],
        "body_encoding": encoded["body_encoding"],
    }


@workflows.activity(
    name="http-request-to-file",
    start_to_close_timeout=timedelta(minutes=30),
    retry_policy_max_attempts=1,
)
async def request_to_file(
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
    """Executes the request and writes the response body to a Nextcloud file path.

    Nothing is uploaded when the request fails (no partial silent writes); an
    existing target file is never overwritten (collision suffix _2, _3, ...).
    The body inputs are JSON-safe strings across the activity boundary and are
    validated/decoded inside _request_core, before any request is sent.

    Args:
        url (str): Absolute request URL.
        method (str): Normalized HTTP method.
        headers (dict[str, str]): Per-request header overrides.
        body (str): Optional plain-text request body (mutually exclusive with
            body_base64).
        body_base64 (str): Optional base64-encoded request body (decoded inside,
            binary-safe).
        user_agent (str): Explicit client identity (empty = library default).
        timeout_s (int): Per-request timeout in seconds.
        max_request_bytes (int): Decoded request-body cap in bytes.
        max_response_bytes (int): Response size cap in bytes.
        max_redirects (int): Redirect bound.
        profile (str): Auth profile name (empty = anonymous request).
        output_path (str): Nextcloud target path for the body.
        apply_changes (bool): False = dry run (nothing is written; action "planned"
            with the planned output path).
        connector (str): File connector name (empty = default).

    Returns:
        dict[str, Any]: Dict with action "written" (or "planned" on a dry run),
        status, final_url, content_type, size and the actual target path `output`.
    """
    import shutil

    logger.info("request to file %s %s -> %s", method, _safe_url(url), output_path)
    nc = file_client(connector)
    workdir = tempfile.mkdtemp(prefix="http-request-")
    try:
        local = os.path.join(workdir, "body")
        result = await _request_core(
            url,
            method,
            headers,
            body,
            body_base64,
            user_agent,
            timeout_s,
            max_request_bytes,
            max_response_bytes,
            max_redirects,
            profile,
        )
        await run_with_heartbeat(
            _write_file,
            local,
            result["body_bytes"],
            detail={"phase": "write", "bytes": result["size"]},
        )
        parent = output_path.rsplit("/", 1)[0] if "/" in output_path else ""
        target_name = unique_filename(
            output_path.rsplit("/", 1)[-1], await list_names(nc, parent)
        )
        target = f"{parent}/{target_name}" if parent else target_name
        if not apply_changes:
            return {
                "action": "planned",
                "url": _safe_url(url),
                "status": result["status"],
                "final_url": result["final_url"],
                "content_type": result["content_type"],
                "size": result["size"],
                "output": target,
            }
        upload = await nc_call(
            nc,
            "files_upload",
            {
                "path": target,
                "size": result["size"],
                "confirm": True,
                "confirm_shared": True,
            },
        )
        await run_with_heartbeat(
            http_put,
            pick_url(upload, "upload_url", "uploadUrl"),
            local,
            detail={"phase": "upload", "file": target_name},
        )
        return {
            "action": "written",
            "url": _safe_url(url),
            "status": result["status"],
            "final_url": result["final_url"],
            "content_type": result["content_type"],
            "size": result["size"],
            "output": target,
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "HTTP: Request",
    "description": "Executes exactly one HTTP(S) request per run (text or binary-safe body) and returns the response, optionally written to a file.",
}


@workflows.workflow.define(
    name="http-request",
    on_behalf_of=True,
    execution_timeout=timedelta(hours=1),
)
@uses_connectors(*file_connectors.values())
class HttpRequestWorkflow:
    """Stateless Request: one server-side HTTP request per run, returned inline or written to a file."""

    @workflows.workflow.entrypoint
    async def run(self, input: HttpRequestInput) -> dict[str, Any]:
        """Validates the start input and performs the single request.

        Args:
            input (HttpRequestInput): The start input (url, request parameters, auth
                profile, output mode).

        Returns:
            dict[str, Any]: The uniform run report: target (safe URL), kind
            "request", applied and actions (exactly one entry with path, output on
            file mode, action "fetched" / "written" / "planned" / "error") plus a
            credential-free error message when the run aborted early.
        """

        def _wrap(entry: dict[str, Any], error: str | None = None) -> dict[str, Any]:
            """Build the report entry for one request action.

            Args:
                entry (dict[str, Any]): The recorded action entry.
                error (str | None): An optional error message.

            Returns:
                dict[str, Any]: The report entry.
            """
            applied = input.apply_changes and entry.get("action") not in (
                "error",
                "planned",
            )
            report: dict[str, Any] = {
                "target": _safe_url(input.url),
                "kind": "request",
                "applied": applied,
                "actions": [{**entry, "path": _safe_url(input.url)}],
            }
            if error is not None:
                report["error"] = error
            return report

        def _error(message: str) -> dict[str, Any]:
            """Build the error result for a failed request.

            Args:
                message (str): The error message.

            Returns:
                dict[str, Any]: The error result entry.
            """
            return _wrap({"action": "error", "error": message}, error=message)

        url_error = validate_url(input.url)
        if url_error:
            return _error(url_error)
        method, method_error = check_method(input.method)
        if method_error:
            return _error(method_error)
        timeout_s, max_request_bytes, max_response_bytes, max_redirects = clamp_limits(
            input.timeout_s,
            input.max_request_bytes,
            input.max_response_bytes,
            input.max_redirects,
        )
        # fail fast in the workflow (no bytes cross the activity boundary: the
        # activities receive the JSON-safe strings and validate/decode them again
        # inside, before any request is sent); the decoded-size cap is enforced on
        # the encoded length, before any decoding
        _, body_error = resolve_request_body(
            input.body, input.body_base64, max_request_bytes
        )
        if body_error:
            return _error(body_error)
        try:
            if input.output_path:
                connector = input.connector or DEFAULT_FILE_CONNECTOR
                if connector not in file_connectors:
                    return _error(
                        f"unknown connector {input.connector!r}; available "
                        f"(FILE_CONNECTORS_NEXTCLOUD_MCP): {FILE_CONNECTORS_NEXTCLOUD_MCP}"
                    )
                return _wrap(
                    await request_to_file(
                        input.url,
                        method,
                        input.headers,
                        input.body,
                        input.body_base64,
                        input.user_agent,
                        timeout_s,
                        max_request_bytes,
                        max_response_bytes,
                        max_redirects,
                        input.profile,
                        input.output_path,
                        input.apply_changes,
                        connector,
                    )
                )
            return _wrap(
                await request_inline(
                    input.url,
                    method,
                    input.headers,
                    input.body,
                    input.body_base64,
                    input.user_agent,
                    timeout_s,
                    max_request_bytes,
                    max_response_bytes,
                    max_redirects,
                    input.profile,
                    input.apply_changes,
                )
            )
        # EG-COD-40 trust boundary: opaque network/HTTP failure must not raise; error flows on as structured result (issues #276, #299)
        except Exception as exc:  # noqa: BLE001
            logger.info("request failed: %s", exc.__class__.__name__)
            message = str(exc) or exc.__class__.__name__
            cause = exc.__cause__
            if cause is not None and str(cause) and str(cause) not in message:
                message = f"{message}: {cause}"
            # never let a signed query string leak into the result via an
            # exception message that embeds the full request URL
            message = message.replace(input.url, _safe_url(input.url))
            return _error(message)
