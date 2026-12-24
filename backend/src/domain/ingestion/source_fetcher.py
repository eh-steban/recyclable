"""Ports for reading a registered source: fetch its bytes, read its text.

INV-LLM-006: a SourceFetcher is target-restricted. The concrete adapter
enforces the SSRF controls; this module declares the domain contract.
"""

from dataclasses import dataclass
from typing import Protocol


class FetchError(Exception):
    """A fetch that could not be completed safely.

    Covers a refused scheme or address (INV-LLM-006), a body over the size
    cap, a timeout, and HTTP-level errors. A run that meets one writes
    nothing (TR-02).
    """


class UnreadableSourceError(Exception):
    """A fetched body in a format the reader does not read."""


@dataclass(frozen=True, slots=True)
class SourceFetchResult:
    url: str
    body: bytes
    content_type: str


@dataclass(frozen=True, slots=True)
class SourceReading:
    """A source's text, one block per line, and its title if it has one."""

    title: str | None
    text: str


class SourceFetcher(Protocol):
    """Fetches a public http(s) address.

    Implementations check the scheme and every resolved address before
    connecting and after each redirect, cap the body at FETCH_MAX_BYTES and
    the wall-clock time at FETCH_TIMEOUT_S, and raise FetchError on refusal.
    """

    def fetch(self, url: str) -> SourceFetchResult: ...


class SourceReader(Protocol):
    def read(
        self,
        fetched: SourceFetchResult,
        pages: str | None = None,
        *,
        in_columns: bool = False,
    ) -> SourceReading:
        """`pages`, a range like 102-106, limits a PDF to those pages;
        `in_columns` says its lists stand side by side (D69)."""
        ...
