"""A PDF read into lines, in a child process capped in memory and time.

Only the registered pages are read (AC-90), a text line of the page to a
line. A ruled table's row is one line whatever its cells wrap to, the
cells split by tabs, so a row's cells can be named by its table's header
(Jev reads them so). Ligatures are spelled out, so a quote matches the
words a person reads.
"""

import dataclasses
import io
import json
import re
import resource
import sys
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, cast

import pdfplumber
from pdfplumber.page import Page
from pdfplumber.table import Table
from pdfplumber.utils.exceptions import (
    MalformedPDFException,
    PdfminerException,
)

_SPACE: Final = re.compile(r"\s+")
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

    def texts(self) -> list[str]:
        """Every word's text, in the page's reading order."""
        return [
            _clean(text)
            for _, _, _, text in sorted(self._words, key=lambda w: w[1])
        ]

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


def _outside(boxes: list[Box]) -> Callable[[dict[str, object]], bool]:
    """Keeps every object but a character whose middle is in a table, so
    text beside a table is read and the table's own text is not read
    twice."""

    def keep(obj: dict[str, object]) -> bool:
        if obj.get("object_type") != "char":
            return True
        x0, x1, top, bottom = (
            cast(float, obj[key]) for key in ("x0", "x1", "top", "bottom")
        )
        middle = ((x0 + x1) / 2, (top + bottom) / 2)
        return not any(_inside(*middle, box) for box in boxes)

    return keep


def _page_lines(page: Page, words: _Words) -> list[str]:
    """The page's text lines and table rows, top to bottom."""
    tables = page.find_tables()
    rest = page.filter(_outside([cast(Box, table.bbox) for table in tables]))
    text_lines = cast(list[dict[str, float | str]], rest.extract_text_lines())
    placed = [
        (float(line["top"]), _clean(str(line["text"]))) for line in text_lines
    ]
    for table in tables:
        placed.extend(_row_lines(words, table))
    return [text for _, text in sorted(placed, key=lambda p: p[0]) if text]


def missing_words(page: list[str], lines: list[str]) -> list[str]:
    """The page's words that no line read holds, in the page's order."""
    read = Counter(word for line in lines for word in line.split())
    missing: list[str] = []
    for word in page:
        if read[word] > 0:
            read[word] -= 1
        else:
            missing.append(word)
    return missing


class PagesBeyondError(Exception):
    """The registered pages run past the document's last page."""

    count: int

    def __init__(self, count: int) -> None:
        super().__init__(f"the document has {count} pages")
        self.count = count


@dataclass(frozen=True)
class PdfText:
    title: str | None
    lines: list[str]
    # Page number to the words on it that no line holds.
    missing: dict[int, list[str]]


def read_pdf(body: bytes, wanted: range | None) -> PdfText:
    """The PDF's lines, page by page; each page is closed once read, so a
    long document does not hold every page's layout at once."""
    with pdfplumber.open(io.BytesIO(body)) as document:
        count = len(document.pages)
        pages = wanted if wanted is not None else range(1, count + 1)
        if pages.stop - 1 > count:
            raise PagesBeyondError(count)
        lines: list[str] = []
        missing: dict[int, list[str]] = {}
        for number in pages:
            page = document.pages[number - 1]
            try:
                words = _Words(page)
                found = _page_lines(page, words)
            finally:
                page.close()
            lines.extend(found)
            if lost := missing_words(words.texts(), found):
                missing[number] = lost
        metadata = cast(dict[str, object], document.metadata)
        title = metadata.get("Title")
    return PdfText(
        title=title if isinstance(title, str) and title else None,
        lines=lines,
        missing=missing,
    )


# Exit codes of the child process that reads one PDF.
EXIT_UNREADABLE: Final = 2
EXIT_PAGES_BEYOND: Final = 3
EXIT_TOO_LARGE: Final = 4


def _ran_out_of_memory(exc: BaseException) -> bool:
    """pdfplumber wraps a MemoryError from unpacking a stream."""
    cause: BaseException | None = exc
    while cause is not None:
        if isinstance(cause, MemoryError):
            return True
        cause = cause.__cause__ or cause.__context__
    return False


def main(argv: list[str]) -> int:
    """Read the PDF on stdin as a capped child process; write its text as
    JSON. argv: first and last page ("" for all), memory cap in bytes, CPU
    seconds. The caps bound a PDF whose streams unpack far past its size."""
    first, last, memory_cap, cpu_s = argv
    resource.setrlimit(resource.RLIMIT_AS, (int(memory_cap), int(memory_cap)))
    resource.setrlimit(resource.RLIMIT_CPU, (int(cpu_s), int(cpu_s) + 1))
    wanted = range(int(first), int(last) + 1) if first else None
    try:
        found = read_pdf(sys.stdin.buffer.read(), wanted)
        out = json.dumps(dataclasses.asdict(found))
    except PagesBeyondError as exc:
        _ = sys.stderr.write(str(exc.count))
        return EXIT_PAGES_BEYOND
    except MemoryError:
        return EXIT_TOO_LARGE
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
        if _ran_out_of_memory(exc):
            return EXIT_TOO_LARGE
        _ = sys.stderr.write(str(exc)[:500])
        return EXIT_UNREADABLE
    _ = sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
