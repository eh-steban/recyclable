"""Fakes for the SourceFetcher and SourceReader ports."""

from collections.abc import Mapping
from typing import final

from src.domain.ingestion.source_fetcher import (
    FetchError,
    SourceFetchResult,
    SourceReading,
    UnreadableSourceError,
)


@final
class FakeSourceFetcher:
    """Serves a fixed body for every address, or refuses every fetch.

    `refusals` refuses only the addresses it names.
    """

    def __init__(
        self,
        body: bytes = b"",
        *,
        content_type: str = "text/plain",
        refusal: FetchError | None = None,
        refusals: Mapping[str, FetchError] | None = None,
    ) -> None:
        self._body = body
        self._content_type = content_type
        self._refusal = refusal
        self._refusals = refusals or {}
        self.fetched: list[str] = []

    def fetch(self, url: str) -> SourceFetchResult:
        self.fetched.append(url)
        refusal = self._refusals.get(url, self._refusal)
        if refusal is not None:
            raise refusal
        return SourceFetchResult(
            url=url, body=self._body, content_type=self._content_type
        )


@final
class PlainTextReader:
    """Reads any fetched body as UTF-8 text with a fixed title."""

    def __init__(self, title: str | None = None) -> None:
        self._title = title
        self.pages_read: str | None = None
        self.read_in_columns: bool | None = None

    def read(
        self,
        fetched: SourceFetchResult,
        pages: str | None = None,
        *,
        in_columns: bool = False,
    ) -> SourceReading:
        self.pages_read = pages
        self.read_in_columns = in_columns
        return SourceReading(title=self._title, text=fetched.body.decode())


@final
class RefusingReader:
    """Refuses every fetched body, as a reader meeting a format it lacks."""

    def __init__(self, refusal: UnreadableSourceError) -> None:
        self._refusal = refusal

    def read(
        self,
        fetched: SourceFetchResult,
        pages: str | None = None,
        *,
        in_columns: bool = False,
    ) -> SourceReading:
        _ = fetched, pages, in_columns
        raise self._refusal
