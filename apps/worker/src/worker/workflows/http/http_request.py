"""Stateless server-side HTTP request (http-request): executes one request and returns or stores the body.

The design of `http-request` is the **Stateless Request**: every run is complete in
itself, carries no state between runs, and ends with nothing held. A possible future
**Stateful** variant (`http-request-stateful`) would keep a session (login cookie)
alive across a bounded sequence of requests on the same origin; that variant is
deliberately not part of this workflow - a form-login session cookie is single-use per
run (fresh login per run, no session cache).

The workflow runs server-side on the deployment host, where general outbound network
access exists. Per run it performs exactly one request (plus, for form login, one login
POST on the configured form endpoint) - no bulk requests, no automated retry loop.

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

**Egress guard (SSRF protection)**: the worker host has general outbound access, so the
target URL is restricted to public, globally routable addresses - IP literals are
rejected directly, DNS names are resolved per request and rejected when any resolved
address is not public (loopback, RFC1918, link-local incl. cloud metadata
169.254.0.0/16, multicast, reserved). Every redirect hop is re-validated the same way.
An optional host allowlist (`HTTP_REQUEST_ALLOWED_HOSTS`, comma-separated) narrows the
egress further.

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

Authentication (two classic schemes, resolved per origin):

1. HTTP Basic authentication (RFC 7617), and
2. classic HTML form login: credentials are submitted to the configured form endpoint
   and the resulting session cookie is carried for the request (single-use).

Credentials never live in workflow parameters, logs, results or the repository: they are
read from environment variables on the deployment host (declared by name in
`.env.example`, real values only on the host). Which origin uses which credential alias,
the scheme and the form endpoint live - without secrets - in the versioned origin
mapping `deploy/http-origins.yaml` (path override: `HTTP_ORIGINS_CONFIG`). Aliases are
generic (`origin-a`, ...). The start input either names an `auth_alias` explicitly or
the URL is matched against the mapping's `match` prefixes; without a match the request
is anonymous. Authentication failures surface as credential-free errors, e.g.
"authentication rejected for alias `origin-a`".

connector: name of the file connector from FILE_CONNECTOR_NAMES (empty = default); only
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
from typing import Any

import pydantic
from mistralai import workflows
from mistralai.workflows.plugins.mistralai.connectors import uses_connectors

from worker.workflows.util.ocr import run_with_heartbeat
from worker.workflows.util.pdf_ops import (
    DEFAULT_FILE_CONNECTOR,
    FILE_CONNECTOR_NAMES,
    file_client,
    file_connectors,
    http_put,
    list_names,
    nc_call,
    pick_url,
    unique_filename,
)

logger = logging.getLogger("worker.http_request")

# HTTP methods the workflow accepts (configurable method covers plain REST calls)
ALLOWED_METHODS = frozenset(
    {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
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
# path of the versioned origin mapping (no secrets in it); relative paths resolve
# against the process working directory, deployments should set an absolute path
HTTP_ORIGINS_CONFIG = os.environ.get("HTTP_ORIGINS_CONFIG", "deploy/http-origins.yaml")
# optional egress allowlist (env knob): comma-separated host names the workflow may
# contact at all; empty (default) allows every public, globally routable host
HTTP_REQUEST_ALLOWED_HOSTS = frozenset(
    host.strip().lower()
    for host in os.environ.get("HTTP_REQUEST_ALLOWED_HOSTS", "").split(",")
    if host.strip()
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
        url: Absolute http/https URL of the single request per run; no other scheme is
            accepted (protocol scope: HTTP(S) only, ever).
        method: HTTP method (default GET; the set ALLOWED_METHODS also covers REST).
        headers: Additional request headers; entries override the standard
            identification headers (Accept, Accept-Language, User-Agent).
        body: Optional request body (text, sent as UTF-8); only safe for payloads
            that are already valid UTF-8. Mutually exclusive with body_base64.
        body_base64: Optional request body as base64; decoded to raw bytes and sent
            binary-safe (exactly one of body / body_base64 may be set).
        user_agent: Explicit client identity. Empty (default) leaves the User-Agent
            unset, so the underlying HTTP library identifies itself honestly; no
            browser-string list is maintained in the repository.
        timeout_s: Per-request timeout in seconds (clamped to HTTP_TIMEOUT_MAX_S).
        max_request_bytes: Maximum decoded request-body size in bytes (clamped to
            HTTP_MAX_REQUEST_BYTES_CAP); a larger body is an error before any request
            is sent, never truncated silently.
        max_response_bytes: Maximum response body size in bytes (clamped to
            HTTP_MAX_RESPONSE_BYTES_CAP); larger responses are an error, never
            truncated silently.
        max_redirects: Bound on followed redirects (clamped to HTTP_MAX_REDIRECTS_CAP).
        auth_alias: Credential alias from the origin mapping (deploy/http-origins.yaml).
            Empty: the URL is matched against the mapping's match prefixes; without a
            match the request is anonymous.
        output_path: Nextcloud file path for write-to-file mode (text and binary);
            empty (default) returns the body inline in the result.
        connector: File connector name for write-to-file mode (empty = default).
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
    auth_alias: str = ""
    output_path: str = ""
    connector: str = ""


def _is_public_ip_literal(host: str) -> bool | None:
    """Whether a host string is an IP literal, and whether that literal is public.

    Args:
        host: The URL hostname (lowercased, brackets stripped by urlsplit).

    Returns:
        None when host is a DNS name (not an IP literal), otherwise True when the
        literal is globally routable, False for loopback/private/link-local/etc.
    """
    import ipaddress

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    return ip.is_global


def _safe_url(url: str) -> str:
    """The URL without query string and fragment, for logs, results and errors.

    Signed URLs carry their token in the query string; the documented rule is that
    signed URLs never appear in logs, results or error messages, so every URL that
    leaves the module goes through this helper.

    Args:
        url: The full request URL.

    Returns:
        scheme://host[:port]/path — query and fragment stripped.
    """
    import urllib.parse

    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def validate_url(url: str) -> str | None:
    """Checks that a URL is absolute with an http/https scheme and a public target.

    IP literals are checked directly (pure, no DNS); DNS names are resolved and
    checked per request inside the activity (see ensure_public_target), also on
    every redirect hop.

    Args:
        url: The URL from the start input.

    Returns:
        None when valid, otherwise a human-readable error message.
    """
    import urllib.parse

    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return f"url must be absolute with scheme http or https: {_safe_url(url)!r}"
    host = parts.hostname or ""
    if _is_public_ip_literal(host) is False:
        return f"url host {host!r} is not a public, globally routable address"
    return None


def _resolve_host(host: str, port: int) -> list[str]:
    """Resolves a host name to its IP addresses (blocking; called via to_thread).

    Args:
        host: The DNS name to resolve.
        port: The port (part of the getaddrinfo service argument).

    Returns:
        The list of resolved IP address strings.

    Raises:
        OSError: When the name does not resolve.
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
        url: The absolute request URL (initial or redirect target).
        resolver: Host -> addresses function (injectable for tests); defaults to
            DNS via :func:`_resolve_host`.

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
    literal = _is_public_ip_literal(host)
    if literal is False:
        raise RequestError(f"host {host!r} is not a public, globally routable address")
    if literal is None:
        port = parts.port or (443 if parts.scheme == "https" else 80)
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


def check_method(method: str) -> tuple[str, str | None]:
    """Checks the request method against ALLOWED_METHODS.

    Args:
        method: The method from the start input (any case).

    Returns:
        Tuple (normalized method, error): the uppercase method and None when valid,
        otherwise the normalized method and a human-readable error message.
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
        timeout_s: Requested per-request timeout in seconds.
        max_request_bytes: Requested maximum decoded request-body size in bytes.
        max_response_bytes: Requested maximum response size in bytes.
        max_redirects: Requested redirect bound.

    Returns:
        Tuple (timeout_s, max_request_bytes, max_response_bytes, max_redirects) clamped
        into [1, HTTP_TIMEOUT_MAX_S], [1, HTTP_MAX_REQUEST_BYTES_CAP],
        [1, HTTP_MAX_RESPONSE_BYTES_CAP] and [0, HTTP_MAX_REDIRECTS_CAP].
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
        body: Optional plain-text request body.
        body_base64: Optional base64-encoded request body.
        max_decoded_bytes: Optional cap on the decoded body size in bytes.

    Returns:
        Tuple (body bytes or None when no body, error): the encoded/decoded body and
        None when valid, otherwise None and a human-readable error message.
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
        extra: Per-request headers from the start input; they override the defaults.
        user_agent: Explicit client identity (empty = library default).

    Returns:
        The header dict to send.
    """
    headers: dict[str, str] = {
        "Accept": DEFAULT_ACCEPT,
        "Accept-Language": DEFAULT_ACCEPT_LANGUAGE,
    }
    headers.update(extra)
    if user_agent:
        headers["User-Agent"] = user_agent
    return headers


def parse_origin_mapping(text: str) -> list[dict[str, Any]]:
    """Parses and validates the origin mapping YAML (secret-free configuration).

    Args:
        text: Raw YAML text of the origin mapping file.

    Returns:
        The list of origin entries (dicts with alias, match, scheme and, depending
        on the scheme, form_url/username_field/password_field/username_env/password_env).

    Raises:
        RequestError: When the YAML is not a mapping with an "origins" list of valid
            entries (message never contains credential values).
    """
    import yaml

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RequestError(f"origin mapping is not valid YAML: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("origins"), list):
        raise RequestError('origin mapping must be a mapping with an "origins" list')
    origins: list[dict[str, Any]] = []
    for entry in data["origins"]:
        if not isinstance(entry, dict):
            raise RequestError("origin mapping entries must be mappings")
        alias = str(entry.get("alias") or "").strip()
        match = str(entry.get("match") or "").strip()
        scheme = str(entry.get("scheme") or "").strip().lower()
        if not alias or not match:
            raise RequestError("every origin entry needs a non-empty alias and match")
        if scheme not in ("basic", "form"):
            raise RequestError(
                f"origin alias `{alias}`: scheme must be basic or form, got {scheme!r}"
            )
        for key in ("username_env", "password_env"):
            if not str(entry.get(key) or "").strip():
                raise RequestError(
                    f"origin alias `{alias}`: missing {key} (env var name, not a value)"
                )
        if scheme == "form":
            for key in ("form_url", "username_field", "password_field"):
                if not str(entry.get(key) or "").strip():
                    raise RequestError(
                        f"origin alias `{alias}`: form scheme needs {key}"
                    )
        origins.append(entry)
    return origins


def find_origin(
    origins: list[dict[str, Any]], url: str, auth_alias: str
) -> dict[str, Any] | None:
    """Selects the origin mapping entry for a request.

    An explicit alias wins, but only when the request URL actually belongs to that
    entry's origin (scheme + host + port of the entry's `match`): credentials must
    never be sent to an arbitrary URL. Otherwise the first entry whose `match`
    origin fits the URL applies (same scheme, host and port — never a raw string
    prefix, so a lookalike host like `files.example.org.evil.tld` cannot match);
    without either the request is anonymous.

    Args:
        origins: Parsed origin mapping entries.
        url: The request URL.
        auth_alias: Explicit credential alias from the start input (empty = auto-match).

    Returns:
        The matching entry dict, or None for an anonymous request.

    Raises:
        RequestError: When an explicit alias is not present in the mapping, or is not
            configured for the request URL's origin (message names the alias and the
            URL's host, never any credential).
    """
    import urllib.parse

    if auth_alias:
        for entry in origins:
            if str(entry.get("alias")) == auth_alias:
                if not _url_matches_origin(url, str(entry.get("match", ""))):
                    host = urllib.parse.urlsplit(url).hostname or ""
                    raise RequestError(
                        f"auth alias {auth_alias!r} is not configured for host "
                        f"{host!r}; request refused, no credentials sent"
                    )
                return entry
        known = sorted(str(entry.get("alias")) for entry in origins)
        raise RequestError(
            f"unknown auth alias {auth_alias!r}; configured aliases: {known}"
        )
    for entry in origins:
        if _url_matches_origin(url, str(entry.get("match", ""))):
            return entry
    return None


def _url_origin(url: str) -> tuple[str, str, int]:
    """The origin (scheme, host, effective port) of a URL, for cross-origin checks.

    Args:
        url: An absolute URL.

    Returns:
        Tuple (scheme, lowercase host, effective port with scheme defaults); the port
        is 0 when the URL has no parseable port.
    """
    import urllib.parse

    parts = urllib.parse.urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        port = None
    default = {"http": 80, "https": 443}.get(parts.scheme.lower(), 0)
    return parts.scheme.lower(), (parts.hostname or "").lower(), port or default


def _url_matches_origin(url: str, match: str) -> bool:
    """Whether a request URL belongs to an origin mapping entry's `match` origin.

    Compares scheme, host and port (with the scheme defaults) of both URLs instead of
    a raw string prefix, so an entry never applies to a lookalike host.

    Args:
        url: The request URL.
        match: The entry's `match` value (an absolute URL of the origin, any path).

    Returns:
        True when both URLs share scheme, host and effective port.
    """
    import urllib.parse

    url_parts = urllib.parse.urlsplit(url)
    match_parts = urllib.parse.urlsplit(match)
    try:
        url_port = url_parts.port
        match_port = match_parts.port
    except ValueError:
        return False
    if url_parts.scheme.lower() != match_parts.scheme.lower():
        return False
    if (url_parts.hostname or "").lower() != (match_parts.hostname or "").lower():
        return False
    default = {"http": 80, "https": 443}.get(url_parts.scheme.lower())
    return (url_port or default) == (match_port or default)


def load_origin_mapping(config_path: str) -> list[dict[str, Any]]:
    """Loads the origin mapping file (file I/O, therefore only called from activities).

    Args:
        config_path: Path of the origin mapping YAML (HTTP_ORIGINS_CONFIG).

    Returns:
        The parsed entries; empty list when the file does not exist (anonymous mode).

    Raises:
        RequestError: When the file exists but is invalid.
    """
    if not os.path.exists(config_path):
        return []
    with open(config_path, encoding="utf-8") as handle:
        return parse_origin_mapping(handle.read())


def read_credential(env_name: str, alias: str) -> str:
    """Reads one credential value from a host environment variable.

    Args:
        env_name: Name of the environment variable (named by the origin mapping).
        alias: Credential alias, used in the error message instead of any value.

    Returns:
        The credential value.

    Raises:
        RequestError: When the variable is unset or empty; the message names the alias
            and the variable name, never the value.
    """
    value = os.environ.get(env_name, "")
    if not value:
        raise RequestError(
            f"credential alias `{alias}` is not configured on the host "
            f"(environment variable {env_name} is unset)"
        )
    return value


def _write_file(path: str, data: bytes) -> None:
    """Writes bytes to a local file (sync helper, called from activities only).

    Args:
        path: Local destination path.
        data: The exact bytes to write.
    """
    with open(path, "wb") as handle:
        handle.write(data)


def encode_body(body: bytes) -> dict[str, str]:
    """Encodes a response body for the inline result without transforming it.

    Args:
        body: Raw response body bytes exactly as delivered by the server.

    Returns:
        Dict with `body` and `body_encoding`: UTF-8 text when the body decodes
        strictly as UTF-8, otherwise the base64 of the raw bytes.
    """
    try:
        return {"body": body.decode("utf-8"), "body_encoding": "utf-8"}
    except UnicodeDecodeError:
        return {
            "body": base64.b64encode(body).decode("ascii"),
            "body_encoding": "base64",
        }


async def _form_login(client: Any, entry: dict[str, Any], alias: str) -> str:
    """Performs one classic form login and returns the session cookie header value.

    The cookie is single-use per run (Stateless Request): a fresh login happens
    on every request, nothing is cached between runs.

    Args:
        client: The httpx.AsyncClient of the current request.
        entry: Origin mapping entry (scheme "form").
        alias: Credential alias for credential-free error messages.

    Returns:
        The Cookie header value carrying the session cookie.

    Raises:
        RequestError: When credentials are missing or the login is rejected; the
            message never contains credential values or the cookie.
    """
    username = read_credential(str(entry["username_env"]), alias)
    password = read_credential(str(entry["password_env"]), alias)
    login_url = str(entry["form_url"])
    fields = {
        str(entry["username_field"]): username,
        str(entry["password_field"]): password,
    }
    # no redirect following on the login POST: the Set-Cookie of the direct answer
    # is the session, a followed redirect would blur which response authenticated
    response = await client.post(login_url, data=fields, follow_redirects=False)
    if not 200 <= response.status_code < 400 or not response.cookies:
        raise RequestError(f"authentication rejected for alias `{alias}`")
    return "; ".join(f"{name}={value}" for name, value in response.cookies.items())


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
    material is stripped - the session cookie (Cookie header), an Authorization
    header and basic auth are not forwarded to the redirect target; the request
    continues anonymously from there on.

    Args:
        client: The httpx.AsyncClient (timeout already set; redirects NOT followed
            by the client, this loop handles them).
        method: Normalized HTTP method.
        url: Absolute request URL.
        headers: Request headers (never logged, may carry the session cookie).
        body: Optional raw request body bytes (already decoded; sent as-is, binary-safe).
        auth: httpx auth object for basic authentication, or None.
        max_response_bytes: Hard cap on the response body size.
        max_redirects: Bound on followed redirects (already clamped).

    Returns:
        Dict with status, final_url, content_type, size and body_bytes.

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
                if _url_origin(next_url) != _url_origin(current_url):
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
    auth_alias: str,
) -> dict[str, Any]:
    """Resolves authentication and performs the one request (runs inside activities).

    All I/O and all secret handling happen here, inside the activity: the workflow
    itself only ever passes the credential alias, so no secret crosses the workflow
    boundary into the execution history. The body inputs stay JSON-safe strings across
    the activity boundary (raw bytes are not JSON-serializable); they are validated and
    decoded here, before any request - including a form-login POST - is sent.

    Args:
        url: Absolute request URL.
        method: Normalized HTTP method.
        headers: Per-request header overrides.
        body: Optional plain-text request body (mutually exclusive with body_base64).
        body_base64: Optional base64-encoded request body (decoded here, binary-safe).
        user_agent: Explicit client identity (empty = library default).
        timeout_s: Per-request timeout in seconds (already clamped).
        max_request_bytes: Decoded request-body cap in bytes (already clamped).
        max_response_bytes: Response size cap (already clamped).
        max_redirects: Redirect bound (already clamped).
        auth_alias: Credential alias (empty = auto-match or anonymous).

    Returns:
        The response metadata plus the body (see _stream_response).

    Raises:
        RequestError: On invalid body inputs (before any request), configuration,
            authentication or request failures.
    """
    import httpx

    body_bytes, body_error = resolve_request_body(body, body_base64, max_request_bytes)
    if body_error:
        raise RequestError(body_error)
    origins = load_origin_mapping(HTTP_ORIGINS_CONFIG)
    entry = find_origin(origins, url, auth_alias)
    request_headers = build_request_headers(headers, user_agent)
    auth: Any = None
    if entry is not None and str(entry["scheme"]) == "basic":
        alias = str(entry["alias"])
        auth = httpx.BasicAuth(
            read_credential(str(entry["username_env"]), alias),
            read_credential(str(entry["password_env"]), alias),
        )
    timeout = httpx.Timeout(timeout_s)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        if entry is not None and entry["scheme"] == "form":
            alias = str(entry["alias"])
            cookie = await _form_login(client, entry, alias)
            request_headers["Cookie"] = cookie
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
    auth_alias: str,
) -> dict[str, Any]:
    """Executes the request and returns metadata plus the body for the inline result.

    The body inputs are JSON-safe strings across the activity boundary and are
    validated/decoded inside _request_core, before any request is sent.

    Args:
        url: Absolute request URL.
        method: Normalized HTTP method.
        headers: Per-request header overrides.
        body: Optional plain-text request body (mutually exclusive with body_base64).
        body_base64: Optional base64-encoded request body (decoded inside, binary-safe).
        user_agent: Explicit client identity (empty = library default).
        timeout_s: Per-request timeout in seconds.
        max_request_bytes: Decoded request-body cap in bytes.
        max_response_bytes: Response size cap in bytes.
        max_redirects: Redirect bound.
        auth_alias: Credential alias (empty = auto-match or anonymous).

    Returns:
        Dict with action "fetched", status, final_url, content_type, size and the
        encoded body (see encode_body).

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
        auth_alias,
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
        "action": "fetched",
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
    auth_alias: str,
    output_path: str,
    connector: str = "",
) -> dict[str, Any]:
    """Executes the request and writes the response body to a Nextcloud file path.

    Nothing is uploaded when the request fails (no partial silent writes); an
    existing target file is never overwritten (collision suffix _2, _3, ...).
    The body inputs are JSON-safe strings across the activity boundary and are
    validated/decoded inside _request_core, before any request is sent.

    Args:
        url: Absolute request URL.
        method: Normalized HTTP method.
        headers: Per-request header overrides.
        body: Optional plain-text request body (mutually exclusive with body_base64).
        body_base64: Optional base64-encoded request body (decoded inside, binary-safe).
        user_agent: Explicit client identity (empty = library default).
        timeout_s: Per-request timeout in seconds.
        max_request_bytes: Decoded request-body cap in bytes.
        max_response_bytes: Response size cap in bytes.
        max_redirects: Redirect bound.
        auth_alias: Credential alias (empty = auto-match or anonymous).
        output_path: Nextcloud target path for the body.
        connector: File connector name (empty = default).

    Returns:
        Dict with action "written", status, final_url, content_type, size and the
        actual target path `to`.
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
            auth_alias,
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
            "to": target,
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
            input: The start input (url, request parameters, auth alias, output mode).

        Returns:
            The run result dict: action "fetched" (inline body) / "written" (file
            mode) / "error" with a credential-free error message.
        """
        url_error = validate_url(input.url)
        if url_error:
            return {"action": "error", "url": _safe_url(input.url), "error": url_error}
        method, method_error = check_method(input.method)
        if method_error:
            return {
                "action": "error",
                "url": _safe_url(input.url),
                "error": method_error,
            }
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
            return {"action": "error", "url": _safe_url(input.url), "error": body_error}
        try:
            if input.output_path:
                connector = input.connector or DEFAULT_FILE_CONNECTOR
                if connector not in file_connectors:
                    return {
                        "action": "error",
                        "url": _safe_url(input.url),
                        "error": (
                            f"unknown connector {input.connector!r}; available "
                            f"(FILE_CONNECTOR_NAMES): {FILE_CONNECTOR_NAMES}"
                        ),
                    }
                return await request_to_file(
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
                    input.auth_alias,
                    input.output_path,
                    connector,
                )
            return await request_inline(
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
                input.auth_alias,
            )
        except Exception as exc:
            logger.info("request failed: %s", exc.__class__.__name__)
            message = str(exc) or exc.__class__.__name__
            cause = exc.__cause__
            if cause is not None and str(cause) and str(cause) not in message:
                message = f"{message}: {cause}"
            # never let a signed query string leak into the result via an
            # exception message that embeds the full request URL
            message = message.replace(input.url, _safe_url(input.url))
            return {"action": "error", "url": _safe_url(input.url), "error": message}
