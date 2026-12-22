"""Anchoring: the source passage closest to a model's stated support (D21).

The model words its support in its own words; anchoring finds the real
passage it rewords, and that passage, cut from the source as read, is
the quote (TR-07). A support close to no passage is likely invented.

The source's lines are the extraction prompt's lines: a sentence, a
semicolon item, or the part on either side of a colon. A comma-list item
and a parenthetical are passages of their own, and a run of up to three
lines is one passage, for a table row read a cell to a line (an HTML
table, or a PDF table drawn without rules).
"""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Final

from src.domain.quote_normalize import normalize

# TODO: verify -- Task 3.5 sets it from the eval run's calibration.
ANCHOR_MIN_RATIO: Final = 0.6
# A rule's source wording this close to a passage is on the page (D51).
WORDING_MIN_RATIO: Final = 0.9
MAX_RUN_LINES: Final = 3
# A window over this many characters keeps to the neighbouring lines of
# the prompt's sense, and is cut to this length where those run long, so
# Jev never reads a page set as one long line (D13). No longer passage is
# a quote.
MAX_WINDOW_CHARS: Final = 2000

# A sentence ends at a stop before a space, the end, or a capital: a
# reader may join "recycling.That" across a dropped tag.
# A closing quotation mark after the stop belongs to the sentence.
_CLAUSE_END: Final = re.compile(
    r"\n|;|:(?=\s)|[.!?][\"\u201d\u2019']?(?=\s|$|[A-Z])"
)
_KEEPS_END: Final = frozenset(".!?")
_TRIM: Final = " \t\r\n.;:,"


@dataclass(frozen=True, slots=True)
class Passage:
    """A span of the source text: `text` is `source[start:end]`."""

    start: int
    end: int
    text: str


@dataclass(frozen=True, slots=True)
class Anchor:
    passage: Passage
    ratio: float


def _key(text: str) -> str:
    return normalize(text).casefold()


def _span(text: str, start: int, end: int, trim: str) -> Passage | None:
    while start < end and text[start] in trim:
        start += 1
    while end > start and text[end - 1] in trim:
        end -= 1
    if start == end:
        return None
    return Passage(start, end, text[start:end])


def _clauses(text: str) -> list[Passage]:
    clauses: list[Passage] = []
    start = 0
    for match in _CLAUSE_END.finditer(text):
        end = match.end() if match.group()[0] in _KEEPS_END else match.start()
        clause = _span(text, start, end, " \t\r\n,")
        if clause is not None:
            clauses.append(clause)
        start = match.end()
    last = _span(text, start, len(text), " \t\r\n,")
    if last is not None:
        clauses.append(last)
    return clauses


def _pieces(text: str, clause: Passage) -> list[Passage]:
    """The clause's comma items, if it has several, and parentheticals."""
    items: list[Passage] = []
    inner: list[Passage] = []
    depth = 0
    item_start = clause.start
    open_at = clause.start
    for at in range(clause.start, clause.end):
        char = text[at]
        if char == "(":
            if depth == 0:
                open_at = at + 1
            depth += 1
        elif char == ")" and depth > 0:
            depth -= 1
            if depth == 0:
                inner.append(Passage(open_at, at, text[open_at:at]))
        elif char == "," and depth == 0:
            items.append(Passage(item_start, at, ""))
            item_start = at + 1
    pieces = [Passage(item_start, clause.end, "")] if items else []
    spans = [*items, *pieces, *inner]
    found = [_span(text, p.start, p.end, _TRIM) for p in spans]
    return [p for p in found if p is not None]


def _lines(text: str) -> list[Passage]:
    lines: list[Passage] = []
    start = 0
    for line in text.split("\n"):
        found = _span(text, start, start + len(line), " \t\r")
        if found is not None:
            lines.append(found)
        start += len(line) + 1
    return lines


def _list_name(line: Passage) -> str:
    return _key(line.text).strip(_TRIM)


_TABLE_TITLE: Final = re.compile(r"^Table \d+:.*$", re.MULTILINE)
# A table's title may wrap once; more lines before cells is not a header.
MAX_TITLE_LINES: Final = 2
# A page break's header and footer lines between two rows of one table.
MAX_BREAK_LINES: Final = 3

CLASS_HEADING: Final = "material class"

# A line that is only the name of a list of items.
_LIST_NAMES: Final = frozenset({"accepted", "not accepted"})
# A line further below a list's name than this is not taken as its item.
MAX_LIST_LINES: Final = 20
_THROW_OUT: Final = re.compile(
    r"\bwhen in doubt,? throw (?:it|them) (?:out|away)\b", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class _Row:
    """A table row: where it starts, its table's title, and its cells."""

    start: int
    title: str
    headings: list[str]
    cells: list[str]


def _longest_gap(lines: list[str]) -> int:
    """The most lines in a row without cells."""
    longest = run = 0
    for line in lines:
        run = 0 if "\t" in line else run + 1
        longest = max(longest, run)
    return longest


class SourcePassages:
    """Every passage of one source, ready to score supports against."""

    _text: str
    _clauses: list[Passage]
    _lines: list[Passage]
    _candidates: list[tuple[Passage, str]]

    def __init__(self, source_text: str) -> None:
        self._text = source_text
        self._clauses = _clauses(source_text)
        self._lines = _lines(source_text)
        runs = [
            Passage(
                first.start,
                last.end,
                source_text[first.start : last.end],
            )
            for size in range(2, MAX_RUN_LINES + 1)
            for first, last in zip(
                self._clauses, self._clauses[size - 1 :], strict=False
            )
        ]
        pieces = [
            piece
            for clause in self._clauses
            for piece in _pieces(source_text, clause)
        ]
        self._candidates = [
            (passage, _key(passage.text))
            for passage in (*self._clauses, *pieces, *runs)
            if len(passage.text) <= MAX_WINDOW_CHARS
        ]

    def best(self, support: str) -> Anchor | None:
        """The closest passage and its similarity, however low."""
        matcher = SequenceMatcher(None, autojunk=False)
        matcher.set_seq2(_key(support))
        best: Anchor | None = None
        for passage, key in self._candidates:
            matcher.set_seq1(key)
            floor = -1.0 if best is None else best.ratio
            if matcher.real_quick_ratio() <= floor:
                continue
            if matcher.quick_ratio() <= floor:
                continue
            ratio = matcher.ratio()
            if ratio > floor:
                best = Anchor(passage, ratio)
        return best

    def anchor(
        self, support: str, min_ratio: float = ANCHOR_MIN_RATIO
    ) -> Passage | None:
        """The passage the support rewords, or None if none is close."""
        found = self.best(support)
        if found is None or found.ratio < min_ratio:
            return None
        return found.passage

    def section(self, heading: str) -> tuple[Passage, ...]:
        """The lines that begin with the heading, as a word or more.

        The reader sets a section on one line led by its heading
        ("Metals. Not Accepted: Scrap metal; ..."), so "Metals" is the
        lines of both "Metals. Accepted" and "Metals. Not Accepted".
        """
        key = _key(heading.strip(_TRIM))
        if not key:
            return ()
        return tuple(
            line
            for line in self._lines
            if (found := _key(line.text)).startswith(key)
            and not found[len(key) : len(key) + 1].isalnum()
        )

    def table_title(self, passage: Passage) -> str | None:
        """The title of the table the passage sits in, if any: the nearest
        "Table N:" line above it. A row alone does not say which list it
        is on."""
        titles = [
            match.group().strip()
            for match in _TABLE_TITLE.finditer(self._text, 0, passage.start)
        ]
        return titles[-1] if titles else None

    def list_name(self, passage: Passage) -> str | None:
        """The named list an item is under ("Not Accepted"), if one starts
        within MAX_LIST_LINES above it.

        The section above the list is left out: a plain-text page does not
        mark which line is a heading, and a wrong one would mislead.
        """
        above = [line for line in self._lines if line.end <= passage.start]
        return next(
            (
                line.text.strip(_TRIM)
                for line in reversed(above[-MAX_LIST_LINES:])
                if _list_name(line) in _LIST_NAMES
            ),
            None,
        )

    def throw_out_line(self) -> str | None:
        """The page's line telling people to throw out what it does not
        take ("When in doubt, throw it out!"), if it has one."""
        return next(
            (
                line.text[:MAX_WINDOW_CHARS]
                for line in self._lines
                if _THROW_OUT.search(line.text)
            ),
            None,
        )

    def table_row(self, passage: Passage) -> str | None:
        """The row the passage sits in as a sentence: its table's title,
        then each cell named by its column heading; None outside a row."""
        row = self._row(passage)
        if row is None:
            return None
        named = "; ".join(
            f"{heading.strip()} is {cell.strip()}"
            if heading.strip()
            else cell.strip()
            for heading, cell in zip(row.headings, row.cells, strict=True)
            if cell.strip()
        )
        return f"{row.title}. {named}."

    def without_class(self, passage: Passage) -> Passage:
        """The passage less its row's leading material class ("Metal"),
        which names the group of rows and not the item. A first cell under
        any other heading may be the item, so it stays."""
        row = self._row(passage)
        if row is None or row.headings[0].strip().casefold() != CLASS_HEADING:
            return passage
        start = row.start + len(row.cells[0]) + 1
        row_end = row.start + len("\t".join(row.cells))
        if passage.start >= start or not start < passage.end <= row_end:
            return passage
        return Passage(start, passage.end, self._text[start : passage.end])

    def _row(self, passage: Passage) -> _Row | None:
        """The table row the passage starts in.

        The reader splits a PDF row's cells by tabs. The header is the row
        of cells right under a "Table N:" title, or under its one wrapped
        line; rows follow it, with at most a page break's few lines
        between. None for the header itself, a row shaped unlike it, or
        cells under no such title.
        """
        start = self._text.rfind("\n", 0, passage.start) + 1
        end = self._text.find("\n", passage.start)
        row = self._text[start : len(self._text) if end < 0 else end]
        titles = list(_TABLE_TITLE.finditer(self._text, 0, start))
        if "\t" not in row or not titles:
            return None
        below = self._text[titles[-1].start() : start].split("\n")[:-1]
        header_at = next(
            (i for i, line in enumerate(below) if "\t" in line), None
        )
        if header_at is None or header_at > MAX_TITLE_LINES:
            return None
        header = below[header_at]
        if row == header or _longest_gap(below[header_at:]) > MAX_BREAK_LINES:
            return None
        headings = header.split("\t")
        cells = row.split("\t")
        if len(cells) != len(headings):
            return None
        title = " ".join(" ".join(below[:header_at]).split())
        return _Row(start, title, headings, cells)

    def window(self, passage: Passage) -> str:
        """The passage's lines and one line on each side (D13)."""
        for spans in (self._lines, self._clauses):
            window = self._around(spans, passage)
            if len(window) <= MAX_WINDOW_CHARS:
                return window
        spare = max(MAX_WINDOW_CHARS - len(passage.text), 0)
        end = min(
            passage.start + MAX_WINDOW_CHARS - spare // 2, len(self._text)
        )
        start = max(end - MAX_WINDOW_CHARS, 0)
        return self._text[start : start + MAX_WINDOW_CHARS]

    def _around(self, spans: list[Passage], passage: Passage) -> str:
        inside = [
            i
            for i, span in enumerate(spans)
            if span.start < passage.end and passage.start < span.end
        ]
        if not inside:
            return passage.text
        first = spans[max(inside[0] - 1, 0)]
        last = spans[min(inside[-1] + 1, len(spans) - 1)]
        return self._text[first.start : last.end]
