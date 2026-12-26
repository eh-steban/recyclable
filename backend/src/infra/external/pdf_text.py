"""A PDF read into lines, in a child process capped in memory and time.

Only the registered pages are read (AC-90), a text line of the page to a
line; a page set in columns is read a column at a time, its wrapped lines
joined. A ruled table's row is one line whatever its cells wrap to, the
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


@dataclass(frozen=True, slots=True)
class _Run:
    """Words side by side on one line, with no gap as wide as a gutter."""

    x0: float
    x1: float
    top: float
    bottom: float
    text: str

    @property
    def height(self) -> float:
        return self.bottom - self.top


# A gutter is at least this many times the usual line's height wide.
_GUTTER: Final = 0.8
# Text side by side in fewer lines than this is a row, not two columns.
_COLUMN_LINES: Final = 3
# A blank band across the page this many lines tall parts two sections.
_SECTION_BAND: Final = 2.0
# Lines this close in height are set in one size.
_ONE_SIZE: Final = 0.5
# Words this many times the height of the list beside them are its label.
_LABEL: Final = 2.0
_BULLETS: Final = frozenset("•●○◦▪■–-*·")


def _runs(page: Page) -> list[_Run]:
    """The page's text as runs, each line of it split at its wide gaps. A
    bullet stays with the words it marks, however wide the gap."""
    words = cast(list[dict[str, float | str]], page.extract_words())
    runs: list[_Run] = []
    for w in words:
        run = _Run(
            float(w["x0"]),
            float(w["x1"]),
            float(w["top"]),
            float(w["bottom"]),
            _clean(str(w["text"])),
        )
        last = runs[-1] if runs else None
        if last is None or not _continues(last, run):
            runs.append(run)
            continue
        runs[-1] = _Run(
            last.x0,
            run.x1,
            min(last.top, run.top),
            max(last.bottom, run.bottom),
            f"{last.text} {run.text}",
        )
    return runs


def _continues(last: _Run, word: _Run) -> bool:
    height = min(last.height, word.height)
    gap = word.x0 - last.x1
    return (
        _level(last, word)
        and gap > -height
        and (gap < height * _GUTTER or last.text in _BULLETS)
    )


def _gap(spans: list[tuple[float, float]]) -> tuple[float, float]:
    """The widest gap between the spans, and its middle; (0, 0) for none."""
    widest = (0.0, 0.0)
    spans = sorted(spans)
    end = spans[0][1]
    for start, stop in spans[1:]:
        widest = max(widest, (start - end, (start + end) / 2))
        end = max(end, stop)
    return widest


def _usual_height(runs: list[_Run]) -> float:
    return sorted(r.height for r in runs)[len(runs) // 2]


def _sides(runs: list[_Run]) -> tuple[list[_Run], list[_Run]] | None:
    """The runs left and right of a gutter no run crosses, or None."""
    width, middle = _gap([(r.x0, r.x1) for r in runs])
    if width < _usual_height(runs) * _GUTTER:
        return None
    return (
        [r for r in runs if r.x1 <= middle],
        [r for r in runs if r.x0 >= middle],
    )


def _columns_of(
    runs: list[_Run], *, tables: bool
) -> tuple[list[_Run], list[_Run]] | None:
    """The sides of the gutter when they are two columns, else None."""
    sides = _sides(runs)
    if (
        sides is None
        or min(len(_lines_of(side)) for side in sides) < _COLUMN_LINES
        or (tables and _is_table(*sides))
    ):
        return None
    return sides


def _side_label(runs: list[_Run]) -> tuple[_Run, list[_Run]] | None:
    """Large words standing alone beside a list ("NO!"), and that list: the
    words name it, so they are read before it."""
    sides = _sides(runs)
    if sides is None:
        return None
    left, right = sides
    if len(left) == 1 and left[0].height >= _LABEL * _usual_height(right):
        return left[0], right
    return None


def _lines_of(runs: list[_Run]) -> list[_Run]:
    """The runs level with one another joined, top to bottom."""
    lines: list[list[_Run]] = []
    for run in sorted(runs, key=lambda r: r.bottom):
        if lines and _level(lines[-1][0], run):
            lines[-1].append(run)
        else:
            lines.append([run])
    return [
        _Run(
            min(r.x0 for r in line),
            max(r.x1 for r in line),
            min(r.top for r in line),
            max(r.bottom for r in line),
            " ".join(r.text for r in sorted(line, key=lambda r: r.x0)),
        )
        for line in lines
    ]


def _level(one: _Run, other: _Run) -> bool:
    return abs(one.bottom - other.bottom) < min(one.height, other.height) / 2


def _is_table(left: list[_Run], right: list[_Run]) -> bool:
    """Whether the sides may be the cells of a table with no borders, whose
    rows must not be parted: an item and its answer ("Glass jars", "Yes").
    One side has no bullets and stands level with the other on every line.
    Two plain lists set so pass for one too (D69), unless each side is
    mostly comma-parted lists, whose lines run on to the line below them,
    not across."""
    sides = _lines_of(left), _lines_of(right)
    if all(_is_running_list(side) for side in sides):
        return False
    return any(
        not any(line.text[0] in _BULLETS for line in side)
        and all(
            any(
                _level(line, other)
                # An answer centred beside an item of two lines.
                or (len(side) < len(across) and _overlap(line, other))
                for other in across
            )
            for line in side
        )
        for side, across in (sides, sides[::-1])
    )


def _is_running_list(side: list[_Run]) -> bool:
    """Whether a line breaks off and half hold a comma: in a table, one
    wrapped cell breaks off among cells that do not."""
    commas = sum("," in line.text for line in side)
    return any(map(_breaks_off, side[:-1])) and 2 * commas >= len(side)


def _breaks_off(line: _Run) -> bool:
    return line.text.endswith((",", "&"))


def _overlap(one: _Run, other: _Run) -> bool:
    return one.top < other.bottom and other.top < one.bottom


def _in_columns(runs: list[_Run], *, tables: bool) -> list[list[_Run]]:
    """The runs parted into the blocks a person reads one after another:
    cut down a gutter where there is one, else across the widest blank
    band, and each part cut again. A band tall enough to part sections is
    cut first, so a table under two columns is not cut with them; one that
    only spaces out the same two columns is not a section's end. `tables`
    is off for a page the owner marked as set in columns (D69): nothing on
    it is taken for a table with no borders."""
    if len(runs) < 2 * _COLUMN_LINES:
        return [runs]
    band, middle = _gap([(r.top, r.bottom) for r in runs])
    above = [r for r in runs if r.bottom <= middle]
    below = [r for r in runs if r.top >= middle]
    columns = _columns_of(runs, tables=tables)
    sections = band >= _SECTION_BAND * _usual_height(runs) and not (
        columns
        and _columns_of(above, tables=tables)
        and _columns_of(below, tables=tables)
    )
    if not sections:
        if (labelled := _side_label(runs)) is not None:
            label, rest = labelled
            return [[label], *_in_columns(rest, tables=tables)]
        if columns is not None:
            left, right = columns
            return [
                *_in_columns(left, tables=tables),
                *_in_columns(right, tables=tables),
            ]
        sides = _sides(runs)
        if band <= 0 or (tables and sides is not None and _is_table(*sides)):
            return [runs]
    blocks = [
        *_in_columns(above, tables=tables),
        *_in_columns(below, tables=tables),
    ]
    return blocks if len(blocks) > 2 else [runs]


def _block_lines(runs: list[_Run]) -> list[str]:
    """A block's lines, a wrapped one joined to the one it runs on from: it
    is indented under a bullet, or its first word would not have fitted at
    the column's edge. A capital there starts an item of its own ("No
    plastic bags"). Lines of cells side by side are rows, never joined."""
    rows = _lines_of(runs)
    if len(rows) < len(runs):
        return [row.text for row in rows]
    edge = max(r.x1 for r in runs)
    listed = _run_on_lines(rows)
    lines: list[str] = []
    last: _Run | None = None
    bullet: _Run | None = None
    for at, run in enumerate(rows):
        first = run.text.split(" ", 1)[0]
        wrapped = at in listed or (
            last is not None
            and first not in _BULLETS
            and run.top - last.bottom < run.height / 2
            and abs(run.height - last.height) < 1
            and (
                (bullet is not None and run.x0 > bullet.x0 + run.height / 4)
                or (
                    not first[0].isupper()
                    and last.x1 + run.height / 4 + _width(run, first) > edge
                )
            )
        )
        if wrapped:
            lines[-1] = f"{lines[-1]} {run.text}"
        else:
            lines.append(run.text)
            bullet = run if first in _BULLETS else None
        last = run
    return lines


def _run_on_lines(rows: list[_Run]) -> set[int]:
    """The lines that go on with the line above in one list set as a
    paragraph ("Paper Towels, Napkins, Coffee / Filters, Tea Bags, / Skewers").
    Its lines are of one size, one of them breaks off, and every line but the
    last holds a comma, so an item under the list stays its own line."""
    joined: set[int] = set()
    start = 0
    for at in range(1, len(rows) + 1):
        if at < len(rows) and _same_paragraph(rows[at - 1], rows[at]):
            continue
        if any(_breaks_off(row) for row in rows[start : at - 1]):
            joined.update(range(start + 1, at))
        start = at
    return joined


def _same_paragraph(above: _Run, below: _Run) -> bool:
    return (
        "," in above.text
        and below.text[0] not in _BULLETS
        and below.top - above.bottom < below.height / 2
        and abs(below.height - above.height) < _ONE_SIZE
    )


def _width(run: _Run, word: str) -> float:
    return (run.x1 - run.x0) * len(word) / len(run.text)


def _page_lines(page: Page, words: _Words, *, in_columns: bool) -> list[str]:
    """The page's text lines and table rows, top to bottom; a page with no
    table set in columns is read a column at a time."""
    # Boxes drawn around nothing are decoration, not a table.
    tables = [
        table
        for table in page.find_tables()
        if words.within(cast(Box, table.bbox))
    ]
    # A frame round a label, as on a drawing, has no columns to keep apart.
    ruled = any(len(row.cells) > 1 for table in tables for row in table.rows)
    if not ruled and (runs := _runs(page)):
        blocks = _in_columns(runs, tables=not in_columns)
        if len(blocks) > 1:
            return [line for block in blocks for line in _block_lines(block)]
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


def read_pdf(
    body: bytes, wanted: range | None, *, in_columns: bool = False
) -> PdfText:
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
                found = _page_lines(page, words, in_columns=in_columns)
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

IN_COLUMNS: Final = "in-columns"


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
    seconds, and IN_COLUMNS or "". The caps bound a PDF whose streams unpack
    far past its size."""
    first, last, memory_cap, cpu_s, layout = argv
    resource.setrlimit(resource.RLIMIT_AS, (int(memory_cap), int(memory_cap)))
    resource.setrlimit(resource.RLIMIT_CPU, (int(cpu_s), int(cpu_s) + 1))
    wanted = range(int(first), int(last) + 1) if first else None
    try:
        found = read_pdf(
            sys.stdin.buffer.read(), wanted, in_columns=layout == IN_COLUMNS
        )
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
