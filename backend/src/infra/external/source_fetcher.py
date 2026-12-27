"""HttpSourceFetcher -- SSRF-safe HTTP source fetcher.

INV-LLM-006: every fetch
enforces the deny list before any network I/O and after each redirect
hop. Private, loopback, link-local, cloud-metadata and CGNAT addresses
are refused, as is any scheme other than http and https.

1. All-address validation: _assert_all_safe() refuses the request if ANY
   address getaddrinfo() yields is denied, so an attacker who orders a
   public address first and a private one second is still caught.
2. CGNAT (RFC 6598): 100.64.0.0/10 is not `is_private` in Python's
   ipaddress module, so the deny list checks it explicitly.
3. Pinned-IP connections: after validation the connection goes to the
   first validated address directly, with no second getaddrinfo() inside
   the HTTP client (DNS rebinding / TOCTOU). The Host header and SNI keep
   the original hostname, so TLS and virtual hosting work. The opener
   carries a pinned handler for both schemes, so urllib never adds its
   stock, unpinned one, and an http-to-https redirect stays pinned.
4. Redirect re-check: _SSRFRedirectHandler validates every address of the
   redirect target before following it and re-pins the next connection
   to those addresses. It refuses a cross-host redirect, whose TLS name
   the pinned connection could not serve.

_resolve_all_ips and _http_get are thin seams tests patch, so tests never
patch socket or urllib internals.
"""

import http.client
import ipaddress
import logging
import socket
import ssl
import time
import urllib.parse
import urllib.request
from http.client import HTTPMessage
from typing import IO, Final, cast, final, override
from urllib.error import URLError

from opentelemetry import trace

from src.domain.ingestion.source_fetcher import FetchError, SourceFetchResult

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

FETCH_MAX_BYTES: Final[int] = 5 * 1024 * 1024
FETCH_TIMEOUT_S: Final[int] = 30
# Some hosts refuse Python's default agent with a 403.
FETCH_USER_AGENT: Final[str] = "RecyclableBot/1.0"

# RFC 6598 shared address space (CGNAT); not in Python's is_private set.
_CGNAT_NETWORK: Final = ipaddress.ip_network("100.64.0.0/10")
# http.client's own default read size.
_BLOCKSIZE: Final[int] = 8192


# ---------------------------------------------------------------------------
# Address checks
# ---------------------------------------------------------------------------


def _resolve_all_ips(host: str) -> list[str]:
    """Every address getaddrinfo() yields for host; FetchError if none."""
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, OSError) as exc:
        raise FetchError(f"DNS resolution failed for {host!r}: {exc}") from exc

    if not infos:
        raise FetchError(f"Could not resolve host: {host!r}")

    return [str(info[4][0]) for info in infos]


def _is_private_address(addr_str: str) -> bool:
    """True if addr_str is an address no public site is served from.

    An address that does not parse is treated as denied: its safety
    cannot be shown. IPv4-mapped IPv6 is unwrapped for the CGNAT check;
    `is_private` and `is_link_local` already unwrap it.
    """
    try:
        addr = ipaddress.ip_address(addr_str)
    except ValueError:
        return True

    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
    ):
        return True

    if isinstance(addr, ipaddress.IPv4Address):
        return addr in _CGNAT_NETWORK

    if addr.is_site_local:
        return True
    mapped = addr.ipv4_mapped
    return mapped is not None and mapped in _CGNAT_NETWORK


def _assert_all_safe(host: str, url: str) -> list[str]:
    """Resolve host, refuse it if ANY address is denied, return them all.

    The caller pins its connection to the returned addresses, so the
    address checked is the address connected to.
    """
    ips = _resolve_all_ips(host)
    for ip in ips:
        if _is_private_address(ip):
            msg = (
                f"Fetch of {url!r} rejected: resolved to private/internal"
                + f" address {ip!r}"
            )
            raise FetchError(msg)
    return ips


# ---------------------------------------------------------------------------
# Pinned-IP connections (DNS rebinding / TOCTOU)
# ---------------------------------------------------------------------------


class _PinnedResponse(http.client.HTTPResponse):
    """A response whose socket's read timeout can shrink to a deadline."""

    _read_sock: socket.socket

    def __init__(
        self,
        sock: socket.socket,
        debuglevel: int = 0,
        method: str | None = None,
        url: str | None = None,
    ) -> None:
        super().__init__(sock, debuglevel, method, url)
        self._read_sock = sock

    def limit_next_read(self, seconds: float) -> None:
        self._read_sock.settimeout(seconds)


@final
class _PinnedHTTPConnection(http.client.HTTPConnection):
    """Connects to a pre-validated address; the Host header keeps the name."""

    response_class = _PinnedResponse
    _pinned_ip: str

    def __init__(
        self,
        host: str,
        pinned_ip: str,
        *,
        port: int | None,
        timeout: float,
        source_address: tuple[str, int] | None,
        blocksize: int,
    ) -> None:
        super().__init__(
            host,
            port,
            timeout=timeout,
            source_address=source_address,
            blocksize=blocksize,
        )
        self._pinned_ip = pinned_ip

    @override
    def connect(self) -> None:
        self.sock = socket.create_connection(
            (self._pinned_ip, self.port or 80),
            timeout=self.timeout,
        )


@final
class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connects to a pre-validated address; TLS SNI keeps the hostname."""

    response_class = _PinnedResponse
    _pinned_ip: str
    _original_host: str

    def __init__(
        self,
        host: str,
        pinned_ip: str,
        original_host: str,
        *,
        port: int | None,
        timeout: float,
        source_address: tuple[str, int] | None,
        blocksize: int,
    ) -> None:
        super().__init__(
            host,
            port,
            timeout=timeout,
            source_address=source_address,
            blocksize=blocksize,
        )
        self._pinned_ip = pinned_ip
        self._original_host = original_host

    @override
    def connect(self) -> None:
        plain_sock = socket.create_connection(
            (self._pinned_ip, self.port or 443),
            timeout=self.timeout,
        )
        ctx = ssl.create_default_context()
        self.sock = ctx.wrap_socket(
            plain_sock,
            server_hostname=self._original_host,
        )


# ---------------------------------------------------------------------------
# urllib handlers: pinned connections and the redirect guard
# ---------------------------------------------------------------------------


@final
class _Pin:
    """The validated addresses the next connection goes to.

    Shared by the scheme handlers and the redirect handler, which replaces
    them with each hop's own validated addresses.
    """

    ips: list[str]

    def __init__(self, ips: list[str]) -> None:
        self.ips = ips


class _SSRFHTTPHandler(urllib.request.HTTPHandler):
    _pin: _Pin

    def __init__(self, pin: _Pin) -> None:
        super().__init__()
        self._pin = pin

    @override
    def http_open(
        self, req: urllib.request.Request
    ) -> http.client.HTTPResponse:
        pinned = self._pin.ips[0]

        def _make_conn(
            host: str,
            /,
            *,
            port: int | None = None,
            timeout: float = FETCH_TIMEOUT_S,
            source_address: tuple[str, int] | None = None,
            blocksize: int = _BLOCKSIZE,
        ) -> http.client.HTTPConnection:
            return _PinnedHTTPConnection(
                host,
                pinned,
                port=port,
                timeout=timeout,
                source_address=source_address,
                blocksize=blocksize,
            )

        return self.do_open(_make_conn, req)


class _SSRFHTTPSHandler(urllib.request.HTTPSHandler):
    _pin: _Pin
    _original_host: str

    def __init__(self, pin: _Pin, original_host: str) -> None:
        super().__init__()
        self._pin = pin
        self._original_host = original_host

    @override
    def https_open(
        self, req: urllib.request.Request
    ) -> http.client.HTTPResponse:
        pinned = self._pin.ips[0]
        original_host = self._original_host

        # `context` is accepted because urllib passes one; connect() builds
        # its own default context so certificates are always verified.
        def _make_conn(
            host: str,
            /,
            *,
            port: int | None = None,
            timeout: float = FETCH_TIMEOUT_S,
            source_address: tuple[str, int] | None = None,
            blocksize: int = _BLOCKSIZE,
            context: ssl.SSLContext | None = None,
        ) -> http.client.HTTPConnection:
            _ = context
            return _PinnedHTTPSConnection(
                host,
                pinned,
                original_host,
                port=port,
                timeout=timeout,
                source_address=source_address,
                blocksize=blocksize,
            )

        return self.do_open(_make_conn, req)


class _SSRFRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Re-checks and re-pins every redirect hop; refuses other hosts.

    Following a cross-host redirect would mean rebuilding the pinned
    connection for the new host; a single registered page never needs it.
    """

    _original_host: str
    _pin: _Pin

    def __init__(self, original_host: str, pin: _Pin) -> None:
        super().__init__()
        self._original_host = original_host
        self._pin = pin

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        parsed = urllib.parse.urlparse(newurl)

        if parsed.scheme not in ("http", "https"):
            raise FetchError(
                f"Fetch rejected: redirect to scheme {parsed.scheme!r}"
                + " is not http/https"
            )

        new_host = parsed.hostname or ""
        if new_host and new_host != self._original_host:
            raise FetchError(
                f"Fetch of {req.full_url!r} rejected: cross-host redirect"
                + f" to {newurl!r} (original host {self._original_host!r},"
                + f" redirect host {new_host!r})"
            )

        if new_host:
            self._pin.ips = _assert_all_safe(new_host, newurl)

        return super().redirect_request(req, fp, code, msg, headers, newurl)


# ---------------------------------------------------------------------------
# HTTP GET seam
# ---------------------------------------------------------------------------


def _build_opener(
    validated_ips: list[str], original_host: str
) -> urllib.request.OpenerDirector:
    """An opener whose every connection, on either scheme, is pinned."""
    pin = _Pin(validated_ips)
    return urllib.request.build_opener(
        _SSRFRedirectHandler(original_host, pin),
        _SSRFHTTPHandler(pin),
        _SSRFHTTPSHandler(pin, original_host),
    )


def _read_body(response: http.client.HTTPResponse, ends_at: float) -> bytes:
    """Read at most FETCH_MAX_BYTES + 1 bytes, all before ends_at.

    read1 returns after one receive, so a body that trickles in is caught
    between receives, and each receive may wait only for the time left.
    """
    chunks: list[bytes] = []
    size = 0
    while size <= FETCH_MAX_BYTES and not response.isclosed():
        left = ends_at - time.monotonic()
        if left <= 0:
            raise TimeoutError("the body was still arriving")
        if isinstance(response, _PinnedResponse):
            response.limit_next_read(left)
        chunk = response.read1(min(_BLOCKSIZE, FETCH_MAX_BYTES + 1 - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
    return b"".join(chunks)


def _http_get(
    url: str,
    timeout: float,
    validated_ips: list[str],
    original_host: str,
) -> tuple[bytes, str]:
    """Fetch url over a pinned connection; return (body, Content-Type).

    The whole fetch, body included, must finish within timeout seconds.
    Reads at most FETCH_MAX_BYTES + 1 bytes, so an oversize body is
    detected without buffering all of it. The Content-Type falls back to
    application/octet-stream when the server omits it.
    """
    ends_at = time.monotonic() + timeout
    opener = _build_opener(validated_ips, original_host)
    opener.addheaders = [("User-Agent", FETCH_USER_AGENT)]
    try:
        response = cast(
            http.client.HTTPResponse, opener.open(url, timeout=timeout)
        )
        body = _read_body(response, ends_at)
        content_type = response.headers.get(
            "Content-Type", "application/octet-stream"
        )
        return body, content_type
    except TimeoutError as exc:
        raise FetchError(
            f"Fetch of {url!r} timed out after {timeout}s"
        ) from exc
    except URLError as exc:
        if "timed out" in str(exc).lower():
            raise FetchError(
                f"Fetch of {url!r} timed out after {timeout}s"
            ) from exc
        raise FetchError(f"HTTP error fetching {url!r}: {exc}") from exc
    except FetchError:
        raise
    except Exception as exc:
        raise FetchError(f"Unexpected error fetching {url!r}: {exc}") from exc


# ---------------------------------------------------------------------------
# HttpSourceFetcher
# ---------------------------------------------------------------------------


class HttpSourceFetcher:
    """The SourceFetcher adapter; every check runs before any connection."""

    @tracer.start_as_current_span("fetch_source")
    def fetch(self, url: str) -> SourceFetchResult:
        span = trace.get_current_span()
        span.set_attribute("url.full", url)
        parsed = urllib.parse.urlparse(url)

        if parsed.scheme not in ("http", "https"):
            raise FetchError(
                f"Fetch rejected: scheme {parsed.scheme!r} is not http/https"
            )

        host = parsed.hostname or ""
        validated_ips = _assert_all_safe(host, url)

        logger.info(
            "fetch_source: fetching url=%r timeout=%ds max_bytes=%d",
            url,
            FETCH_TIMEOUT_S,
            FETCH_MAX_BYTES,
        )
        raw, content_type = _http_get(url, FETCH_TIMEOUT_S, validated_ips, host)

        if len(raw) > FETCH_MAX_BYTES:
            raise FetchError(
                f"Fetch of {url!r} rejected: response body {len(raw)} bytes"
                + f" exceeds cap {FETCH_MAX_BYTES} (too large)"
            )

        span.set_attributes(
            {
                "http.response.body.size": len(raw),
                "source.content_type": content_type,
            }
        )
        logger.info(
            "fetch_source: completed url=%r bytes=%d content_type=%s",
            url,
            len(raw),
            content_type,
        )
        return SourceFetchResult(url=url, body=raw, content_type=content_type)
