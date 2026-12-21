"""Reading a PDF: only the registered pages, a line each (AC-90)."""

import pytest

from src.domain.ingestion.source_fetcher import (
    SourceFetchResult,
    UnreadableSourceError,
)
from src.infra.external.source_reader import SourceFormatReader
from tests.utils.pdf import text_pdf

_STATE_LIST = (
    "https://circularactionalliance.org/wp-content/uploads/2026/11/"
    + "CAA-Colorado-Amended-Program-Plan-FINAL-SUBMITTAL.pdf"
)


def _plan() -> SourceFetchResult:
    """A 107-page plan; pages 102-106 hold the state list's tables."""
    pages = [[f"Chapter text on page {n}."] for n in range(1, 108)]
    pages[101] = [
        "Table 21: Minimum Recyclables List and Collection Method",
        "Paper Newspaper, Newsprint Curbside",
    ]
    pages[105] = ["Table 23: Materials Not Collected"]
    return SourceFetchResult(
        url=_STATE_LIST, body=text_pdf(pages), content_type="application/pdf"
    )


def test_only_the_registered_pages_are_read() -> None:
    reading = SourceFormatReader().read(_plan(), pages="102-106")

    lines = reading.text.split("\n")
    assert lines[:2] == [
        "Table 21: Minimum Recyclables List and Collection Method",
        "Paper Newspaper, Newsprint Curbside",
    ]
    assert "Table 23: Materials Not Collected" in lines
    assert "Chapter text on page 104." in lines
    assert "Chapter text on page 101." not in reading.text
    assert "Chapter text on page 107." not in reading.text


def test_a_pdf_registered_without_pages_is_read_whole() -> None:
    reading = SourceFormatReader().read(_plan())

    assert "Chapter text on page 1." in reading.text
    assert "Chapter text on page 107." in reading.text


def test_pages_beyond_the_document_are_refused() -> None:
    with pytest.raises(UnreadableSourceError, match="107 pages"):
        _ = SourceFormatReader().read(_plan(), pages="106-110")


def test_a_body_that_is_not_a_pdf_is_refused() -> None:
    fetched = SourceFetchResult(
        url=_STATE_LIST, body=b"not a pdf", content_type="application/pdf"
    )

    with pytest.raises(UnreadableSourceError):
        _ = SourceFormatReader().read(fetched, pages="102-106")


def test_html_is_still_read_as_html() -> None:
    fetched = SourceFetchResult(
        url="https://example.gov/page",
        body=b"<html><body><p>Glass bottles</p></body></html>",
        content_type="text/html",
    )

    assert SourceFormatReader().read(fetched).text == "Glass bottles"
