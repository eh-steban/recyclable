"""Tests for HttpSourceFetcher -- SSRF controls (INV-LLM-006, TR-02).

Cases include those in private/learnings.md: IPv6 loopback and
link-local, private ranges, the metadata address, a redirect to a
private address through the real redirect handler, and an unresolvable
host.
"""

import socket
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from typing import cast
from unittest.mock import MagicMock, patch
from urllib.request import Request as UrllibRequest

import pytest

from src.domain.ingestion.source_fetcher import FetchError, SourceFetchResult
from src.infra.external.source_fetcher import (
    FETCH_MAX_BYTES,
    FETCH_TIMEOUT_S,
    FETCH_USER_AGENT,
    HttpSourceFetcher,
    _build_opener,
    _http_get,
    _is_private_address,
    _Pin,
    _resolve_all_ips,
    _SSRFRedirectHandler,
)

# Public IP used across safe-fetch helpers (example.com).
_PUBLIC_IP = "93.184.216.34"


def _getaddrinfo_result(
    ip: str,
) -> list[
    tuple[socket.AddressFamily, socket.SocketKind, int, str, tuple[str, int]]
]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]


class TestSchemeValidation:
    def test_ftp_scheme_rejected(self) -> None:
        fetcher = HttpSourceFetcher()
        with pytest.raises(FetchError, match="scheme"):
            fetcher.fetch("ftp://example.com/page")

    def test_file_scheme_rejected(self) -> None:
        fetcher = HttpSourceFetcher()
        with pytest.raises(FetchError, match="scheme"):
            fetcher.fetch("file:///etc/passwd")

    def test_javascript_scheme_rejected(self) -> None:
        fetcher = HttpSourceFetcher()
        with pytest.raises(FetchError, match="scheme"):
            fetcher.fetch("javascript:alert(1)")

    def test_non_http_scheme_rejected_before_dns(self) -> None:
        fetcher = HttpSourceFetcher()
        with (
            patch(
                "src.infra.external.source_fetcher._resolve_all_ips"
            ) as resolve,
            pytest.raises(FetchError, match="scheme"),
        ):
            fetcher.fetch("gopher://example.com/")
        resolve.assert_not_called()

    def test_https_scheme_accepted(self) -> None:
        fetcher = HttpSourceFetcher()
        body = b"<html>Glass bottles are accepted curbside.</html>"
        with _mock_safe_fetch(body):
            result = fetcher.fetch("https://example.com/recycling")
        assert isinstance(result, SourceFetchResult)

    def test_http_scheme_accepted(self) -> None:
        fetcher = HttpSourceFetcher()
        body = b"<html>Recycle cardboard.</html>"
        with _mock_safe_fetch(body):
            result = fetcher.fetch("http://example.com/recycling")
        assert isinstance(result, SourceFetchResult)


class TestSSRFDenyList:
    @pytest.mark.parametrize(
        ("address", "url"),
        [
            ("127.0.0.1", "http://localhost/admin"),
            ("::1", "http://[::1]/"),
            ("10.0.0.1", "http://internal.corp/api"),
            ("172.16.0.1", "http://internal.corp/api"),
            ("192.168.1.1", "http://router.home/"),
            ("169.254.169.254", "http://169.254.169.254/latest/meta-data/"),
            ("fe80::1", "http://[fe80::1]/"),
            ("fd00::1", "http://ula.internal/"),
            ("100.64.0.1", "http://100.64.0.1/"),
            ("100.127.255.255", "http://100.127.255.255/"),
            ("224.0.0.1", "http://multicast.test/"),
            ("ff02::1", "http://multicast.test/"),
            ("fec0::1", "http://site-local.test/"),
        ],
        ids=[
            "ipv4-loopback",
            "ipv6-loopback",
            "rfc1918-10",
            "rfc1918-172",
            "rfc1918-192",
            "metadata",
            "ipv6-link-local",
            "ipv6-ula",
            "cgnat",
            "cgnat-upper",
            "ipv4-multicast",
            "ipv6-multicast",
            "ipv6-site-local",
        ],
    )
    def test_denied_address_rejected(self, address: str, url: str) -> None:
        fetcher = HttpSourceFetcher()
        with (
            _mock_dns([address]),
            patch("src.infra.external.source_fetcher._http_get") as http_get,
            pytest.raises(FetchError, match="private"),
        ):
            fetcher.fetch(url)
        http_get.assert_not_called()

    def test_ipv4_mapped_ipv6_private_rejected(self) -> None:
        assert _is_private_address("::ffff:10.0.0.1")

    def test_ipv4_mapped_ipv6_cgnat_rejected(self) -> None:
        assert _is_private_address("::ffff:100.64.0.1")

    def test_public_address_allowed(self) -> None:
        assert not _is_private_address(_PUBLIC_IP)


class TestMultiAddressDNS:
    """Every address getaddrinfo returns must pass the deny list."""

    def test_public_then_private_rejected(self) -> None:
        fetcher = HttpSourceFetcher()
        with (
            _mock_dns([_PUBLIC_IP, "10.0.0.1"]),
            pytest.raises(FetchError, match="private"),
        ):
            fetcher.fetch("http://evil.example.com/")

    def test_private_then_public_rejected(self) -> None:
        fetcher = HttpSourceFetcher()
        with (
            _mock_dns(["192.168.1.1", _PUBLIC_IP]),
            pytest.raises(FetchError, match="private"),
        ):
            fetcher.fetch("http://evil.example.com/")

    def test_all_public_accepted(self) -> None:
        fetcher = HttpSourceFetcher()
        body = b"<html>Recycling rules.</html>"
        with _mock_safe_fetch(body, dns_ips=[_PUBLIC_IP, "151.101.1.140"]):
            result = fetcher.fetch("https://example.com/")
        assert isinstance(result, SourceFetchResult)


class TestDNSRebindingTOCTOU:
    def test_pinned_connector_never_re_resolves(self) -> None:
        """A second, private resolution is never consulted.

        The connection is pinned to the address validated first, so a
        rebinding DNS answer on a later lookup cannot redirect it.
        """
        fetcher = HttpSourceFetcher()
        body = b"<html>Recycling.</html>"
        with (
            patch(
                "src.infra.external.source_fetcher._resolve_all_ips",
                side_effect=[[_PUBLIC_IP], ["127.0.0.1"]],
            ),
            patch(
                "src.infra.external.source_fetcher._http_get",
                return_value=(body, "text/html"),
            ),
        ):
            result = fetcher.fetch("https://example.com/rebind-test")
        assert isinstance(result, SourceFetchResult)


class TestRedirectSafety:
    def test_redirect_to_private_address_rejected(self) -> None:
        """A same-host redirect whose host now resolves privately is refused.

        Drives the real redirect handler, so the hop's own DNS check runs.
        """
        handler = _SSRFRedirectHandler("example.com", _Pin([_PUBLIC_IP]))
        req = UrllibRequest("https://example.com/page")
        with (
            patch(
                "socket.getaddrinfo",
                return_value=_getaddrinfo_result("10.0.0.5"),
            ),
            pytest.raises(FetchError, match="private"),
        ):
            handler.redirect_request(
                req,
                MagicMock(),
                302,
                "Found",
                MagicMock(),
                "https://example.com/internal",
            )

    def test_redirect_to_non_http_scheme_rejected(self) -> None:
        handler = _SSRFRedirectHandler("example.com", _Pin([_PUBLIC_IP]))
        req = UrllibRequest("https://example.com/page")
        with pytest.raises(FetchError, match="scheme"):
            handler.redirect_request(
                req,
                MagicMock(),
                302,
                "Found",
                MagicMock(),
                "file:///etc/passwd",
            )

    def test_cross_host_redirect_rejected(self) -> None:
        """The pinned connection carries the original host's IP and SNI."""
        handler = _SSRFRedirectHandler("example.com", _Pin([_PUBLIC_IP]))
        req = UrllibRequest("https://example.com/page")
        with pytest.raises(FetchError, match="cross-host redirect"):
            handler.redirect_request(
                req,
                MagicMock(),
                302,
                "Found",
                MagicMock(),
                "https://www.example.com/page",
            )

    def test_same_host_redirect_allowed(self) -> None:
        handler = _SSRFRedirectHandler("example.com", _Pin([_PUBLIC_IP]))
        req = UrllibRequest("https://example.com/old")
        with patch(
            "src.infra.external.source_fetcher._assert_all_safe",
            return_value=[_PUBLIC_IP],
        ):
            result = handler.redirect_request(
                req,
                MagicMock(),
                301,
                "Moved Permanently",
                MagicMock(),
                "https://example.com/new",
            )
        assert result is not None


class TestSchemeChangingRedirect:
    """Every hop connects to its validated address, on either scheme."""

    @pytest.mark.parametrize("scheme", ["http", "https"])
    def test_either_scheme_connects_to_the_pinned_address(
        self, scheme: str
    ) -> None:
        """A hop that changes scheme goes through the same pinned opener."""
        opener = _build_opener([_PUBLIC_IP], "example.com")

        with (
            _recorded_connections() as connections,
            pytest.raises(OSError, match="refused"),
        ):
            _ = opener.open(f"{scheme}://example.com:8080/", timeout=1)

        assert connections == [(_PUBLIC_IP, 8080)]

    def test_http_to_https_redirect_connects_to_the_hops_validated_address(
        self,
    ) -> None:
        with (
            _redirecting_server("https://example.com:{port}/next") as port,
            _recorded_connections() as connections,
            _mock_dns([_PUBLIC_IP]),
            pytest.raises(FetchError),
        ):
            _ = _http_get(
                f"http://example.com:{port}/",
                FETCH_TIMEOUT_S,
                ["127.0.0.1"],
                "example.com",
            )

        assert connections == [("127.0.0.1", port), (_PUBLIC_IP, port)]

    def test_same_scheme_redirect_is_pinned_to_the_hops_address(self) -> None:
        with (
            _redirecting_server("http://example.com:{port}/next") as port,
            _recorded_connections() as connections,
            _mock_dns([_PUBLIC_IP]),
            pytest.raises(FetchError),
        ):
            _ = _http_get(
                f"http://example.com:{port}/",
                FETCH_TIMEOUT_S,
                ["127.0.0.1"],
                "example.com",
            )

        assert connections == [("127.0.0.1", port), (_PUBLIC_IP, port)]


class TestBodySizeCap:
    def test_body_over_cap_rejected(self) -> None:
        fetcher = HttpSourceFetcher()
        oversized = b"x" * (FETCH_MAX_BYTES + 1)
        with (
            _mock_safe_fetch(oversized),
            pytest.raises(FetchError, match="too large"),
        ):
            fetcher.fetch("https://example.com/big")

    def test_body_at_cap_accepted(self) -> None:
        fetcher = HttpSourceFetcher()
        body = b"A" * FETCH_MAX_BYTES
        with _mock_safe_fetch(body):
            result = fetcher.fetch("https://example.com/ok")
        assert len(result.body) == FETCH_MAX_BYTES

    def test_http_get_reads_at_most_cap_plus_one_bytes(self) -> None:
        """An oversize body is never buffered past cap + 1 bytes."""
        requested: list[int] = []

        def endless(size: int) -> bytes:
            requested.append(size)
            return b"x" * size

        mock_response = MagicMock()
        mock_response.read1.side_effect = endless
        mock_response.isclosed.return_value = False
        mock_response.headers.get.return_value = "text/html"
        mock_opener = MagicMock()
        mock_opener.open.return_value = mock_response

        with patch("urllib.request.build_opener", return_value=mock_opener):
            raw, _ct = _http_get(
                "https://example.com/",
                FETCH_TIMEOUT_S,
                [_PUBLIC_IP],
                "example.com",
            )

        assert sum(requested) == FETCH_MAX_BYTES + 1
        assert len(raw) == FETCH_MAX_BYTES + 1


class TestDNSErrorHandling:
    def test_unresolvable_host_raises_fetch_error(self) -> None:
        fetcher = HttpSourceFetcher()
        with (
            patch(
                "socket.getaddrinfo",
                side_effect=socket.gaierror("Name or service not known"),
            ),
            patch("src.infra.external.source_fetcher._http_get") as http_get,
            pytest.raises(FetchError, match="DNS resolution failed"),
        ):
            fetcher.fetch("https://no-such-host.invalid/page")
        http_get.assert_not_called()

    def test_real_dns_gaierror_becomes_fetch_error(self) -> None:
        with (
            patch(
                "socket.getaddrinfo",
                side_effect=socket.gaierror("Name or service not known"),
            ),
            pytest.raises(FetchError, match="DNS resolution failed"),
        ):
            _resolve_all_ips("no-such-host.invalid")

    def test_empty_resolution_becomes_fetch_error(self) -> None:
        with (
            patch("socket.getaddrinfo", return_value=[]),
            pytest.raises(FetchError, match="Could not resolve"),
        ):
            _resolve_all_ips("empty.example.com")


class TestHTTPErrorHandling:
    def test_http_error_raises_fetch_error(self) -> None:
        fetcher = HttpSourceFetcher()
        with (
            _mock_dns([_PUBLIC_IP]),
            patch(
                "src.infra.external.source_fetcher._http_get",
                side_effect=FetchError(
                    "HTTP error fetching 'https://example.com/': ..."
                ),
            ),
            pytest.raises(FetchError, match="HTTP error"),
        ):
            fetcher.fetch("https://example.com/bad")

    def test_timeout_raises_fetch_error(self) -> None:
        fetcher = HttpSourceFetcher()
        timeout_msg = (
            f"Fetch of 'https://x.test/' timed out after {FETCH_TIMEOUT_S}s"
        )
        with (
            _mock_dns([_PUBLIC_IP]),
            patch(
                "src.infra.external.source_fetcher._http_get",
                side_effect=FetchError(timeout_msg),
            ),
            pytest.raises(FetchError, match="timed out"),
        ):
            fetcher.fetch("https://example.com/slow")


class TestFetchResult:
    def test_result_carries_body_url_and_content_type(self) -> None:
        fetcher = HttpSourceFetcher()
        body = b"<html>Recycle glass!</html>"
        with _mock_safe_fetch(body, content_type="text/html; charset=utf-8"):
            result = fetcher.fetch("https://example.com/page")
        assert result.url == "https://example.com/page"
        assert result.body == body
        assert result.content_type == "text/html; charset=utf-8"

    def test_content_type_falls_back_to_octet_stream_when_header_absent(
        self,
    ) -> None:
        mock_response = MagicMock()
        mock_response.read1.side_effect = [b"binary data", b""]
        mock_response.isclosed.return_value = False
        mock_response.headers = {}
        mock_opener = MagicMock()
        mock_opener.open.return_value = mock_response

        with patch("urllib.request.build_opener", return_value=mock_opener):
            _body, content_type = _http_get(
                "https://example.com/blob",
                FETCH_TIMEOUT_S,
                [_PUBLIC_IP],
                "example.com",
            )

        assert content_type == "application/octet-stream"


def test_a_fetch_names_itself_rather_than_python() -> None:
    """Some hosts refuse Python's default agent with a 403."""
    listener = socket.create_server(("127.0.0.1", 0))
    port = cast(tuple[str, int], listener.getsockname())[1]
    listener.settimeout(5)
    received: list[bytes] = []

    def _serve() -> None:
        conn, _addr = listener.accept()
        with conn:
            received.append(conn.recv(65536))
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n"
                + b"Connection: close\r\n\r\n"
            )

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    try:
        _ = _http_get(
            f"http://example.com:{port}/", 5, ["127.0.0.1"], "example.com"
        )
    finally:
        thread.join(timeout=5)
        listener.close()

    assert f"User-Agent: {FETCH_USER_AGENT}".encode() in received[0]
    assert b"Python-urllib" not in received[0]


def test_a_body_with_a_stated_length_is_read_to_its_end() -> None:
    """The response closes its socket at the last byte; reading stops there."""
    body = b"x" * 20000
    listener = socket.create_server(("127.0.0.1", 0))
    port = cast(tuple[str, int], listener.getsockname())[1]
    listener.settimeout(5)

    def _serve() -> None:
        conn, _addr = listener.accept()
        with conn:
            _ = conn.recv(65536)
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/pdf\r\n"
                + f"Content-Length: {len(body)}\r\n\r\n".encode()
                + body
            )
            time.sleep(0.5)

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    try:
        received, content_type = _http_get(
            f"http://example.com:{port}/", 5, ["127.0.0.1"], "example.com"
        )
    finally:
        thread.join(timeout=5)
        listener.close()

    assert received == body
    assert content_type == "application/pdf"


class TestWallClockDeadline:
    def test_a_body_that_trickles_past_the_timeout_is_refused(self) -> None:
        """Each byte beats the per-read timeout; the whole read does not."""
        timeout = 0.5
        with _dripping_server(interval=0.05, run_for=3.0) as port:
            started = time.monotonic()
            with pytest.raises(FetchError, match="timed out"):
                _ = _http_get(
                    f"http://example.com:{port}/",
                    timeout,
                    ["127.0.0.1"],
                    "example.com",
                )
            elapsed = time.monotonic() - started

        assert elapsed < timeout + 0.5

    def test_a_body_that_ends_inside_the_timeout_is_read(self) -> None:
        with _dripping_server(interval=0.01, run_for=0.1) as port:
            body, content_type = _http_get(
                f"http://example.com:{port}/",
                5,
                ["127.0.0.1"],
                "example.com",
            )

        assert body
        assert set(body) == {ord("x")}
        assert content_type == "text/html"


class TestConstants:
    def test_fetch_max_bytes_is_5mb(self) -> None:
        assert FETCH_MAX_BYTES == 5 * 1024 * 1024

    def test_fetch_timeout_s_is_30(self) -> None:
        assert FETCH_TIMEOUT_S == 30


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@contextmanager
def _mock_safe_fetch(
    body: bytes,
    dns_ips: list[str] | None = None,
    content_type: str = "text/html",
) -> Generator[None]:
    """Patch DNS and HTTP so no real network call is made."""
    ips = dns_ips if dns_ips is not None else [_PUBLIC_IP]
    with (
        patch(
            "src.infra.external.source_fetcher._resolve_all_ips",
            return_value=ips,
        ),
        patch(
            "src.infra.external.source_fetcher._http_get",
            return_value=(body, content_type),
        ),
    ):
        yield


@contextmanager
def _mock_dns(ips: list[str]) -> Generator[None]:
    with patch(
        "src.infra.external.source_fetcher._resolve_all_ips",
        return_value=ips,
    ):
        yield


@contextmanager
def _redirecting_server(location: str) -> Generator[int]:
    """A loopback server answering each request with a 302 to location.

    `{port}` in location is filled with the server's own port.
    """
    listener = socket.create_server(("127.0.0.1", 0))
    port = cast(tuple[str, int], listener.getsockname())[1]
    response = (
        "HTTP/1.1 302 Found\r\n"
        + f"Location: {location.format(port=port)}\r\n"
        + "Content-Length: 0\r\nConnection: close\r\n\r\n"
    ).encode()

    listener.settimeout(0.05)
    stop = threading.Event()

    def _serve() -> None:
        while not stop.is_set():
            try:
                conn, _addr = listener.accept()
            except TimeoutError:
                continue
            with conn:
                _ = conn.recv(65536)
                conn.sendall(response)

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        stop.set()
        thread.join(timeout=5)
        listener.close()


@contextmanager
def _dripping_server(interval: float, run_for: float) -> Generator[int]:
    """A loopback server that sends its body one byte per interval.

    It stops after run_for seconds and closes the connection, so a client
    with no overall deadline reads a short body instead of hanging.
    """
    listener = socket.create_server(("127.0.0.1", 0))
    port = cast(tuple[str, int], listener.getsockname())[1]
    listener.settimeout(5)
    headers = (
        b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n"
        + b"Connection: close\r\n\r\n"
    )

    def _serve() -> None:
        try:
            conn, _addr = listener.accept()
        except TimeoutError:
            return
        with conn:
            _ = conn.recv(65536)
            conn.sendall(headers)
            ends_at = time.monotonic() + run_for
            try:
                while time.monotonic() < ends_at:
                    conn.sendall(b"x")
                    time.sleep(interval)
            except OSError:
                return

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        thread.join(timeout=run_for + 5)
        listener.close()


@contextmanager
def _recorded_connections() -> Generator[list[tuple[str, int]]]:
    """Record every address a connection is opened to.

    Only the loopback test server is reached; any other address is
    refused, so no test touches the network.
    """
    connections: list[tuple[str, int]] = []
    real_create_connection = socket.create_connection

    def _create_connection(
        address: tuple[str, int],
        timeout: float | None = None,
        source_address: tuple[str, int] | None = None,
    ) -> socket.socket:
        connections.append(address)
        if address[0] != "127.0.0.1":
            raise ConnectionRefusedError("refused by test")
        return real_create_connection(address, timeout, source_address)

    with patch("socket.create_connection", side_effect=_create_connection):
        yield connections
