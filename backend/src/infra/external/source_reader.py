"""Source readers: fetched HTML or PDF read into text, a line each.

HTML uses the standard library's html.parser. Each block element starts
a new line, so a passage found later follows the page's own lines;
inline markup (em, a, span) stays inside its line. Script, style and
template content is dropped, and the <title> is kept apart as the page's
title.

A PDF is read with pypdf, only the registered pages (AC-90), a text line
of the page to a line; a table row whose cells wrap spans several lines.
Ligatures are spelled out, so a quote matches the words a person reads.
"""

import io
import re
from html.parser import HTMLParser
from typing import Final, override

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from src.domain.ingestion.registered_source import page_numbers
from src.domain.ingestion.source_fetcher import (
    SourceFetchResult,
    SourceReading,
    UnreadableSourceError,
)

_BLOCK_TAGS: Final = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "body",
        "br",
        "caption",
        "dd",
        "details",
        "dialog",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "summary",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
)
_DROPPED_TAGS: Final = frozenset(
    {"head", "noscript", "script", "style", "svg", "template"}
)
_SPACE: Final = re.compile(r"\s+")


class _TextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.title_parts: list[str] = []
        self._line: list[str] = []
        self._dropped_depth: int = 0
        self._in_title: bool = False

    def _end_line(self) -> None:
        line = _SPACE.sub(" ", "".join(self._line)).strip()
        if line:
            self.lines.append(line)
        self._line = []

    @override
    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag == "title":
            self._in_title = True
        elif tag in _DROPPED_TAGS:
            self._dropped_depth += 1
        elif tag in _BLOCK_TAGS:
            self._end_line()

    @override
    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag in _BLOCK_TAGS:
            self._end_line()

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag in _DROPPED_TAGS:
            self._dropped_depth = max(0, self._dropped_depth - 1)
        elif tag in _BLOCK_TAGS:
            self._end_line()

    @override
    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        elif self._dropped_depth == 0:
            self._line.append(data)

    @override
    def close(self) -> None:
        super().close()
        self._end_line()


def _charset(content_type: str) -> str:
    match = re.search(r"charset=([\w-]+)", content_type, re.IGNORECASE)
    return match.group(1) if match else "utf-8"


class HtmlSourceReader:
    def read(
        self, fetched: SourceFetchResult, pages: str | None = None
    ) -> SourceReading:
        _ = pages
        if "html" not in fetched.content_type.lower():
            raise UnreadableSourceError(
                f"cannot read {fetched.url!r}: content type"
                + f" {fetched.content_type!r} is not HTML"
            )
        try:
            markup = fetched.body.decode(_charset(fetched.content_type))
        except LookupError, UnicodeDecodeError:
            markup = fetched.body.decode("utf-8", errors="replace")
        collector = _TextCollector()
        collector.feed(markup)
        collector.close()
        title = _SPACE.sub(" ", "".join(collector.title_parts)).strip()
        return SourceReading(
            title=title or None, text="\n".join(collector.lines)
        )


_LIGATURES: Final = str.maketrans(
    {
        "\ufb00": "ff",
        "\ufb01": "fi",
        "\ufb02": "fl",
        "\ufb03": "ffi",
        "\ufb04": "ffl",
    }
)


class PdfSourceReader:
    def read(
        self, fetched: SourceFetchResult, pages: str | None = None
    ) -> SourceReading:
        try:
            document = PdfReader(io.BytesIO(fetched.body))
            count = len(document.pages)
        except (PyPdfError, ValueError) as exc:
            raise UnreadableSourceError(
                f"cannot read {fetched.url!r} as a PDF: {exc}"
            ) from exc
        wanted = page_numbers(pages) if pages else range(1, count + 1)
        if wanted.stop - 1 > count:
            raise UnreadableSourceError(
                f"cannot read pages {pages} of {fetched.url!r}: it has"
                + f" {count} pages"
            )
        lines = [
            stripped
            for number in wanted
            for line in document.pages[number - 1].extract_text().split("\n")
            if (stripped := _SPACE.sub(" ", line.translate(_LIGATURES)).strip())
        ]
        title = document.metadata.title if document.metadata else None
        return SourceReading(title=title or None, text="\n".join(lines))


class SourceFormatReader:
    """Reads a fetched body as a PDF or as HTML, by its content type."""

    _html: HtmlSourceReader
    _pdf: PdfSourceReader

    def __init__(self) -> None:
        self._html = HtmlSourceReader()
        self._pdf = PdfSourceReader()

    def read(
        self, fetched: SourceFetchResult, pages: str | None = None
    ) -> SourceReading:
        if "pdf" in fetched.content_type.lower():
            return self._pdf.read(fetched, pages)
        return self._html.read(fetched, pages)
