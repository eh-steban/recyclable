"""Source readers: fetched HTML or PDF read into text, a line each.

HTML uses the standard library's html.parser. Each block element starts
a new line, so a passage found later follows the page's own lines;
inline markup (em, a, span) stays inside its line. Script, style and
template content is dropped, and the <title> is kept apart as the page's
title.

A PDF is read with pdfplumber, only the registered pages (AC-90), a text
line of the page to a line. A ruled table's row is one line whatever its
cells wrap to, the cells split by tabs, so a row's cells can be named by
its table's header (Jev reads them so). Ligatures are spelled out, so a
quote matches the words a person reads.
"""

import io
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from html.parser import HTMLParser
from typing import Final, cast, override

import pdfplumber
from pdfplumber.page import Page
from pdfplumber.table import Table
from pdfplumber.utils.exceptions import (
    MalformedPDFException,
    PdfminerException,
)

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


Box = tuple[float, float, float, float]
# Points of slack when comparing a cell's edges to its row's.
_EDGE: Final = 1.0


def _clean(text: str) -> str:
    return _SPACE.sub(" ", text.translate(_LIGATURES)).strip()


def _inside(x: float, y: float, box: Box) -> bool:
    x0, top, x1, bottom = box
    return x0 <= x <= x1 and top <= y <= bottom


class _Words:
    """A page's words, each placed at its middle, so a word crossing a
    border is read once, where most of it is."""

    _ys: list[float]
    _words: list[tuple[float, int, float, str]]

    def __init__(self, page: Page) -> None:
        words = cast(list[dict[str, float | str]], page.extract_words())
        self._words = sorted(
            (
                (float(w["top"]) + float(w["bottom"])) / 2,
                order,
                (float(w["x0"]) + float(w["x1"])) / 2,
                str(w["text"]),
            )
            for order, w in enumerate(words)
        )
        self._ys = [word[0] for word in self._words]

    def within(self, box: Box) -> str:
        """The box's words in the page's reading order."""
        x0, top, x1, bottom = box
        found = self._words[
            bisect_left(self._ys, top) : bisect_right(self._ys, bottom)
        ]
        return _clean(
            " ".join(
                text
                for _, _, x, text in sorted(found, key=lambda w: w[1])
                if x0 <= x <= x1
            )
        )


def _cell_text(words: _Words, cell: Box, top: float, bottom: float) -> str:
    """A cell's words within its row; a cell merged over several rows is
    read whole unless it repeats one label in each of them."""
    band = words.within((cell[0], top, cell[2], bottom))
    if cell[1] >= top - _EDGE and cell[3] <= bottom + _EDGE:
        return band
    whole = words.within(cell)
    if band and not whole.replace(band, "").strip():
        return band
    return whole


def _columns(rows: list[list[Box | None]]) -> list[tuple[float, float]]:
    """Each column's left and right edges: those most of its cells share,
    so a cell across columns does not widen the one it starts in."""
    return [
        Counter(
            (box[0], box[2]) for row in rows if (box := row[i]) is not None
        ).most_common(1)[0][0]
        for i in range(len(rows[0]))
    ]


def _row_lines(words: _Words, table: Table) -> list[tuple[float, str]]:
    """Each row as its cells joined by tabs, with the row's top.

    A cell merged down from the row above is read as that cell; one
    covered by a cell across columns to its left is empty, its words read
    there; one with no borders at all is read within its column.
    """
    rows = cast(list[list[Box | None]], [list(row.cells) for row in table.rows])
    columns = _columns(rows)
    covering: list[Box | None] = [None] * len(columns)
    lines: list[tuple[float, str]] = []
    for row in rows:
        present = [box for box in row if box is not None]
        top = min(box[1] for box in present)
        bottom = min(box[3] for box in present)
        texts: list[str] = []
        for column, ((x0, x1), box) in enumerate(
            zip(columns, row, strict=True)
        ):
            above = covering[column]
            middle = (x0 + x1) / 2
            if box is None and above is not None and above[3] > top + _EDGE:
                box = above
            elif box is None and any(b[0] < middle < b[2] for b in present):
                texts.append("")
                continue
            elif box is None:
                box = (x0, top, x1, bottom)
            covering[column] = box
            texts.append(_cell_text(words, box, top, bottom))
        lines.append((top, "\t".join(texts)))
    return lines


def _page_lines(page: Page) -> list[str]:
    """The page's text lines and table rows, top to bottom."""
    tables = page.find_tables()
    boxes = [cast(Box, table.bbox) for table in tables]
    text_lines = cast(list[dict[str, float | str]], page.extract_text_lines())
    placed = [
        (float(line["top"]), _clean(str(line["text"])))
        for line in text_lines
        if not any(
            _inside(
                (float(line["x0"]) + float(line["x1"])) / 2,
                (float(line["top"]) + float(line["bottom"])) / 2,
                box,
            )
            for box in boxes
        )
    ]
    words = _Words(page)
    for table in tables:
        placed.extend(_row_lines(words, table))
    return [text for _, text in sorted(placed, key=lambda p: p[0]) if text]


class PdfSourceReader:
    def read(
        self, fetched: SourceFetchResult, pages: str | None = None
    ) -> SourceReading:
        wanted = page_numbers(pages) if pages else None
        try:
            with pdfplumber.open(io.BytesIO(fetched.body)) as document:
                count = len(document.pages)
                if wanted is None:
                    wanted = range(1, count + 1)
                if wanted.stop - 1 > count:
                    raise UnreadableSourceError(
                        f"cannot read pages {pages} of {fetched.url!r}: it"
                        + f" has {count} pages"
                    )
                lines: list[str] = []
                for number in wanted:
                    page = document.pages[number - 1]
                    try:
                        lines.extend(_page_lines(page))
                    finally:
                        page.close()
                metadata = cast(dict[str, object], document.metadata)
                title = metadata.get("Title")
        # pdfplumber reads untrusted bytes; a malformed page box or tree
        # surfaces as these rather than its own exceptions.
        except (
            PdfminerException,
            MalformedPDFException,
            TypeError,
            IndexError,
            KeyError,
            ValueError,
        ) as exc:
            raise UnreadableSourceError(
                f"cannot read {fetched.url!r} as a PDF: {exc}"
            ) from exc
        return SourceReading(
            title=title if isinstance(title, str) and title else None,
            text="\n".join(lines),
        )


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
