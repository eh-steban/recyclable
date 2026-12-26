import ipaddress
import threading
import time
from collections import deque
from collections.abc import Callable

from starlette.requests import Request

# Calls one client address may make per window (D26).
RATE_LIMIT = 30
RATE_WINDOW_SECONDS = 60
# All callers together, so a shared or missing address cannot take the
# tool down for everyone, nor many addresses overload it.
GLOBAL_RATE_LIMIT = 600


class RateLimit:
    """A sliding window of calls per client address, held in memory only:
    no address is stored or logged (D19, D26, AC-40)."""

    def __init__(
        self,
        limit: int = RATE_LIMIT,
        window_seconds: int = RATE_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        global_limit: int = GLOBAL_RATE_LIMIT,
    ) -> None:
        self.limit: int = limit
        self._global_limit: int = global_limit
        self._all_calls: deque[float] = deque()
        self.window_seconds: int = window_seconds
        self._clock: Callable[[], float] = clock
        self._calls: dict[str, deque[float]] = {}
        self._lock: threading.Lock = threading.Lock()

    def allow(self, client: str) -> bool:
        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            # Forget idle addresses, so memory holds only the last window's.
            for idle in [
                c for c, calls in self._calls.items() if calls[-1] <= cutoff
            ]:
                del self._calls[idle]
            calls = self._calls.get(client, deque())
            while calls and calls[0] <= cutoff:
                _ = calls.popleft()
            while self._all_calls and self._all_calls[0] <= cutoff:
                _ = self._all_calls.popleft()
            if (
                len(calls) >= self.limit
                or len(self._all_calls) >= self._global_limit
            ):
                return False
            calls.append(now)
            # Stored only once allowed: a rejected caller leaves no empty
            # window for the sweep above to read.
            self._calls[client] = calls
            self._all_calls.append(now)
            return True


def client_key(request: Request | None, client_ip_header: str) -> str:
    """The caller's address: the edge's header when one is configured
    and set, else the socket peer. Headers a caller can write, such as
    X-Forwarded-For, are never read. Calls with no address share one
    window."""
    if request is None:
        return ""
    if client_ip_header:
        edge = request.headers.get(client_ip_header, "").strip()
        if edge:
            return _network(edge)
    return "" if request.client is None else _network(request.client.host)


def _network(address: str) -> str:
    """One home connection holds a whole IPv6 /64, so a window for each
    address would be no limit."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(ip, ipaddress.IPv4Address):
        return address
    if ip.ipv4_mapped is not None:
        return str(ip.ipv4_mapped)
    return str(ipaddress.ip_network((ip.packed, 64), strict=False))
